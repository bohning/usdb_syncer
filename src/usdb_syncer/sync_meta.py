"""Meta data about the synchronization state of a USDB song."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import attrs
from PIL import Image

from usdb_syncer import SongId, SyncMetaId, db, settings, utils
from usdb_syncer.custom_data import CustomData
from usdb_syncer.db import JobStatus
from usdb_syncer.logger import logger
from usdb_syncer.meta_tags import MetaTags

if TYPE_CHECKING:
    from collections.abc import Iterator


SYNC_META_VERSION = 1
SYNC_META_INDENT = 4
# mtimes may deviate up to 2 seconds on different file systems
# See https://en.wikipedia.org/wiki/File_Allocation_Table
MTIME_TOLERANCE_SECS = 2


class SyncMetaTooNewError(Exception):
    """Raised when trying to decode meta info from an incompatible future release."""

    def __str__(self) -> str:
        return "cannot read sync meta written by a future release"


@attrs.define
class ResourceFile:
    """Meta data about a local file."""

    fname: str
    mtime: int
    resource: str
    _is_in_sync: bool | None = None

    @classmethod
    def new(cls, path: Path, resource: str) -> ResourceFile:
        return cls(path.name, utils.get_mtime(path), resource, True)

    @classmethod
    def from_nested_dict(cls, dct: Any) -> ResourceFile | None:
        if (
            isinstance(dct, dict)
            and isinstance(fname := dct.get("fname"), str)
            and isinstance(mtime := dct.get("mtime"), (int, float))
            and isinstance(resource := dct.get("resource"), str)
        ):
            return cls(fname=fname, mtime=int(mtime), resource=resource)
        return None

    @classmethod
    def from_db_row(
        cls, row: tuple[str | None, int | None, str | None]
    ) -> ResourceFile | None:
        if row[0] is None or row[1] is None or row[2] is None:
            return None
        return cls(fname=row[0], mtime=row[1], resource=row[2])

    def is_in_sync(self, folder: Path, force_check: bool = False) -> bool:
        """Check file exists in the given folder and is in sync."""
        if force_check or self._is_in_sync is None:
            path = folder.joinpath(self.fname)
            self._is_in_sync = (
                path.exists()
                and abs(utils.get_mtime(path) - self.mtime) / 1_000_000
                < MTIME_TOLERANCE_SECS
            )
        return self._is_in_sync

    def dimensions(self) -> tuple[int, int] | None:
        return None

    def display_name(self) -> str:
        return self.fname

    def matches_aspect_ratio(self, _expected_ratio: tuple[int, int]) -> bool:
        return True

    def meets_dimensions(self, _minimum_dimensions: tuple[int, int]) -> bool:
        return False


@attrs.define
class ResourceFileText(ResourceFile):
    """Meta data about a local text file."""

    encoding: settings.Encoding | None = None
    newline: settings.Newline | None = None

    def display_name(self) -> str:
        details = [str(value) for value in (self.encoding, self.newline) if value]
        if not details:
            return self.fname
        return f"{self.fname} ({', '.join(details)})"

    @classmethod
    def from_written_file(
        cls,
        path: Path,
        resource: str,
        encoding: settings.Encoding,
        newline: settings.Newline,
    ) -> ResourceFileText:
        file = cls(
            path.name,
            utils.get_mtime(path),
            resource,
            encoding=encoding,
            newline=newline,
        )
        file._is_in_sync = True
        return file

    @classmethod
    def from_nested_dict(cls, dct: Any) -> ResourceFileText | None:
        base_file = ResourceFile.from_nested_dict(dct)
        if base_file is None:
            return None
        try:
            encoding = settings.Encoding(dct.get("encoding"))
        except (ValueError, TypeError):
            encoding = None
        try:
            newline = settings.Newline(dct.get("newline"))
        except (ValueError, TypeError):
            newline = None
        return cls(
            base_file.fname,
            base_file.mtime,
            base_file.resource,
            encoding=encoding,
            newline=newline,
        )

    @classmethod
    def from_text_db_row(cls, row: tuple) -> ResourceFileText | None:
        base_file = ResourceFile.from_db_row(row[:3])
        if base_file is None:
            return None
        try:
            encoding = settings.Encoding(row[3])
        except (ValueError, TypeError):
            encoding = None
        try:
            newline = settings.Newline(row[4])
        except (ValueError, TypeError):
            newline = None
        return cls(
            base_file.fname,
            base_file.mtime,
            base_file.resource,
            encoding=encoding,
            newline=newline,
        )


@attrs.define
class ResourceFileImage(ResourceFile):
    """Meta data about a local image file."""

    width: int | None = None
    height: int | None = None

    def dimensions(self) -> tuple[int, int] | None:
        if self.width is None or self.height is None:
            return None
        return self.width, self.height

    def display_name(self) -> str:
        if dimensions := self.dimensions():
            return f"{self.fname} ({dimensions[0]}x{dimensions[1]})"
        return self.fname

    def matches_aspect_ratio(self, expected_ratio: tuple[int, int]) -> bool:
        if not (dimensions := self.dimensions()):
            return True
        numerator, denominator = expected_ratio
        return dimensions[0] * denominator == dimensions[1] * numerator

    def meets_dimensions(self, minimum_dimensions: tuple[int, int]) -> bool:
        if not (dimensions := self.dimensions()):
            return False
        return (
            dimensions[0] >= minimum_dimensions[0]
            and dimensions[1] >= minimum_dimensions[1]
        )

    @classmethod
    def new(cls, path: Path, resource: str) -> ResourceFileImage:
        with Image.open(path) as image:
            width, height = image.size
        file = cls(
            path.name, utils.get_mtime(path), resource, width=width, height=height
        )
        file._is_in_sync = True
        return file

    @classmethod
    def from_nested_dict(cls, dct: Any) -> ResourceFileImage | None:
        base_file = super().from_nested_dict(dct)
        if base_file is None:
            return None
        width = dct.get("width")
        height = dct.get("height")
        if (
            not isinstance(width, int)
            or isinstance(width, bool)
            or not isinstance(height, int)
            or isinstance(height, bool)
        ):
            width = height = None
        return cls(
            base_file.fname,
            base_file.mtime,
            base_file.resource,
            width=width,
            height=height,
        )

    @classmethod
    def from_image_db_row(
        cls, row: tuple[str | None, int | None, str | None, int | None, int | None]
    ) -> ResourceFileImage | None:
        base_file = ResourceFile.from_db_row(row[:3])
        if base_file is None:
            return None
        return cls(
            base_file.fname,
            base_file.mtime,
            base_file.resource,
            width=row[3],
            height=row[4],
        )


@attrs.define
class ResourceFileAudio(ResourceFile):
    """Meta data about a local audio file."""

    duration: float | None = None
    codec: str | None = None

    def display_name(self) -> str:
        if self.duration is None:
            return self.fname
        seconds = int(self.duration)
        return f"{self.fname} ({seconds // 60:02}:{seconds % 60:02})"

    @classmethod
    def new(cls, path: Path, resource: str) -> ResourceFileAudio:
        details = utils.get_audio_details(path)
        file = cls(
            path.name,
            utils.get_mtime(path),
            resource,
            duration=details[0] if details else None,
            codec=details[1] if details else None,
        )
        file._is_in_sync = True
        return file

    @classmethod
    def from_nested_dict(cls, dct: Any) -> ResourceFileAudio | None:
        base_file = super().from_nested_dict(dct)
        if base_file is None:
            return None
        duration = dct.get("duration")
        codec = dct.get("codec")
        if (
            not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or not isinstance(codec, str)
        ):
            duration = codec = None
        return cls(
            base_file.fname,
            base_file.mtime,
            base_file.resource,
            duration=duration,
            codec=codec,
        )

    @classmethod
    def from_audio_db_row(cls, row: tuple) -> ResourceFileAudio | None:
        base_file = ResourceFile.from_db_row(row[:3])
        if base_file is None:
            return None
        return cls(
            base_file.fname,
            base_file.mtime,
            base_file.resource,
            duration=row[3],
            codec=row[4],
        )


@attrs.define
class ResourceFileVideo(ResourceFile):
    """Meta data about a local video file."""

    duration: float | None = None
    codec: str | None = None

    def display_name(self) -> str:
        if self.duration is None:
            return self.fname
        seconds = int(self.duration)
        return f"{self.fname} ({seconds // 60:02}:{seconds % 60:02})"

    @classmethod
    def new(cls, path: Path, resource: str) -> ResourceFileVideo:
        details = utils.get_video_details(path)
        file = cls(
            path.name,
            utils.get_mtime(path),
            resource,
            duration=details[0] if details else None,
            codec=details[1] if details else None,
        )
        file._is_in_sync = True
        return file

    @classmethod
    def from_nested_dict(cls, dct: Any) -> ResourceFileVideo | None:
        base_file = super().from_nested_dict(dct)
        if base_file is None:
            return None
        duration = dct.get("duration")
        codec = dct.get("codec")
        if (
            not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or not isinstance(codec, str)
        ):
            duration = codec = None
        return cls(
            base_file.fname,
            base_file.mtime,
            base_file.resource,
            duration=duration,
            codec=codec,
        )

    @classmethod
    def from_video_db_row(cls, row: tuple) -> ResourceFileVideo | None:
        base_file = ResourceFile.from_db_row(row[:3])
        if base_file is None:
            return None
        return cls(
            base_file.fname,
            base_file.mtime,
            base_file.resource,
            duration=row[3],
            codec=row[4],
        )


@attrs.define
class Resource:
    """Info about the status and the file of a resource."""

    status: JobStatus
    file: ResourceFile | None = None
    file_type: ClassVar[type[ResourceFile]] = ResourceFile

    @classmethod
    def from_nested_dict(cls, dct: Any) -> Resource | None:
        if not isinstance(dct, dict):
            return None

        status_value = dct.get("status", JobStatus.SUCCESS)
        try:
            status = JobStatus(status_value)
        except (ValueError, TypeError):
            return None

        file: ResourceFile | None = None
        if "fname" in dct and dct.get("fname") is not None:
            file = cls.file_type.from_nested_dict(dct)

        return cls(status, file)

    @classmethod
    def from_db_row(cls, row: tuple) -> Resource | None:
        if (status := row[3]) is None:
            return None

        file = cls.file_type.from_db_row(row[:3])
        return cls(status, file)

    def db_params(
        self, sync_meta_id: SyncMetaId, kind: db.ResourceKind
    ) -> db.ResourceParams:
        return db.ResourceParams(
            sync_meta_id=sync_meta_id,
            kind=kind,
            fname=self.file.fname if self.file else None,
            mtime=self.file.mtime if self.file else None,
            resource=self.file.resource if self.file else None,
            status=self.status,
        )

    def image_dimensions_db_params(
        self, sync_meta_id: SyncMetaId, kind: db.ResourceKind
    ) -> db.ImageDimensionsParams | None:
        if self.file and (dimensions := self.file.dimensions()):
            return db.ImageDimensionsParams(sync_meta_id, kind, *dimensions)
        return None

    def audio_details_db_params(
        self, sync_meta_id: SyncMetaId
    ) -> db.AudioDetailsParams | None:
        if (
            isinstance(self.file, ResourceFileAudio)
            and self.file.duration is not None
            and self.file.codec is not None
        ):
            return db.AudioDetailsParams(
                sync_meta_id, self.file.duration, self.file.codec
            )
        return None

    def video_details_db_params(
        self, sync_meta_id: SyncMetaId
    ) -> db.VideoDetailsParams | None:
        if (
            isinstance(self.file, ResourceFileVideo)
            and self.file.duration is not None
            and self.file.codec is not None
        ):
            return db.VideoDetailsParams(
                sync_meta_id, self.file.duration, self.file.codec
            )
        return None

    def text_details_db_params(
        self, sync_meta_id: SyncMetaId
    ) -> db.TextDetailsParams | None:
        if (
            isinstance(self.file, ResourceFileText)
            and self.file.encoding is not None
            and self.file.newline is not None
        ):
            return db.TextDetailsParams(
                sync_meta_id, self.file.encoding.value, self.file.newline.value
            )
        return None

    def file_in_sync(self, folder: Path) -> bool:
        return bool(self.file and self.file.is_in_sync(folder))


class ImageResource(Resource):
    """Info about the status and file of an image resource."""

    file_type: ClassVar[type[ResourceFile]] = ResourceFileImage

    @classmethod
    def from_db_row(cls, row: tuple) -> ImageResource | None:
        if (status := row[3]) is None:
            return None

        file = ResourceFileImage.from_image_db_row(
            (row[0], row[1], row[2], row[4], row[5])
        )
        return cls(status, file)


class TextResource(Resource):
    """Info about the status and file of a text resource."""

    file_type: ClassVar[type[ResourceFile]] = ResourceFileText

    @classmethod
    def from_db_row(cls, row: tuple) -> TextResource | None:
        if (status := row[3]) is None:
            return None
        return cls(status, ResourceFileText.from_text_db_row(row[:3] + row[4:6]))


class AudioResource(Resource):
    """Info about the status and file of an audio resource."""

    file_type: ClassVar[type[ResourceFile]] = ResourceFileAudio

    @classmethod
    def from_db_row(cls, row: tuple) -> AudioResource | None:
        if (status := row[3]) is None:
            return None
        return cls(status, ResourceFileAudio.from_audio_db_row(row[:3] + row[4:6]))


class VideoResource(Resource):
    """Info about the status and file of a video resource."""

    file_type: ClassVar[type[ResourceFile]] = ResourceFileVideo

    @classmethod
    def from_db_row(cls, row: tuple) -> VideoResource | None:
        if (status := row[3]) is None:
            return None
        return cls(status, ResourceFileVideo.from_video_db_row(row[:3] + row[4:6]))


@attrs.define
class SyncMeta:
    """Meta data about the synchronization state of a USDB song."""

    sync_meta_id: SyncMetaId
    song_id: SongId
    usdb_mtime: int
    path: Path
    mtime: int
    meta_tags: MetaTags
    pinned: bool = False
    txt: Resource | None = None
    audio: Resource | None = None
    vocals: Resource | None = None
    instrumental: Resource | None = None
    video: Resource | None = None
    cover: Resource | None = None
    background: Resource | None = None
    custom_data: CustomData = attrs.field(factory=CustomData)

    @classmethod
    def new(
        cls, song_id: SongId, usdb_mtime: int, folder: Path, meta_tags: MetaTags
    ) -> SyncMeta:
        sync_meta_id = SyncMetaId.new()
        return cls(
            sync_meta_id=sync_meta_id,
            song_id=song_id,
            usdb_mtime=usdb_mtime,
            path=folder.joinpath(sync_meta_id.to_filename()),
            mtime=0,
            meta_tags=meta_tags,
        )

    @classmethod
    def try_from_file(cls, path: Path) -> SyncMeta | None:
        new_id = False
        if (sync_meta_id := SyncMetaId.from_path(path)) is None:
            # might be a legacy file with old-style id
            sync_meta_id = SyncMetaId.new()
            new_id = True
        with path.open(encoding="utf8") as file:
            try:
                dct = json.load(file)
            except (json.decoder.JSONDecodeError, UnicodeDecodeError):
                return None
        if not isinstance(dct, dict):
            return None
        if int(dct["version"]) > SYNC_META_VERSION:
            raise SyncMetaTooNewError
        try:
            meta = cls(
                sync_meta_id=sync_meta_id,
                song_id=SongId(dct["song_id"]),
                usdb_mtime=int(dct.get("usdb_mtime", 0)),
                path=path,
                mtime=utils.get_mtime(path),
                meta_tags=MetaTags.parse(dct["meta_tags"], logger),
                pinned=bool(dct.get("pinned", False)),
                txt=TextResource.from_nested_dict(dct["txt"]),
                audio=AudioResource.from_nested_dict(dct["audio"]),
                vocals=Resource.from_nested_dict(dct.get("vocals")),
                instrumental=Resource.from_nested_dict(dct.get("instrumental")),
                video=VideoResource.from_nested_dict(dct["video"]),
                cover=ImageResource.from_nested_dict(dct["cover"]),
                background=ImageResource.from_nested_dict(dct["background"]),
                custom_data=CustomData(dct.get("custom_data")),
            )
        except (TypeError, KeyError, ValueError):
            return None
        if new_id:
            meta.path = path.with_name(sync_meta_id.to_filename())
            path.rename(meta.path)
            logger.info(f"Assigned new ID to meta file: '{path}' > '{meta.path}'.")
        return meta

    @classmethod
    def from_db_row(cls, row: tuple) -> SyncMeta:
        assert len(row) == 45
        meta = cls(
            sync_meta_id=SyncMetaId(row[0]),
            song_id=SongId(row[1]),
            usdb_mtime=row[2],
            path=Path(row[3]),
            mtime=row[4],
            meta_tags=MetaTags.parse(row[5], logger),
            pinned=bool(row[6]),
        )
        meta.txt = TextResource.from_db_row(row[7:11] + row[43:45])
        meta.audio = AudioResource.from_db_row(row[11:15] + row[39:41])
        meta.vocals = Resource.from_db_row(row[15:19])
        meta.instrumental = Resource.from_db_row(row[19:23])
        meta.video = VideoResource.from_db_row(row[23:27] + row[41:43])
        meta.cover = ImageResource.from_db_row(row[27:33])
        meta.background = ImageResource.from_db_row(row[33:39])
        meta.custom_data = CustomData(db.get_custom_data(meta.sync_meta_id))
        return meta

    @classmethod
    def get_in_folder(cls, folder: Path) -> Iterator[SyncMeta]:
        return (SyncMeta.from_db_row(r) for r in db.get_in_folder(folder))

    @classmethod
    def reset_active(cls, folder: Path) -> None:
        db.reset_active_sync_metas(folder)

    def upsert(self) -> None:
        db.upsert_sync_meta(self.db_params())
        db.update_active_sync_metas(settings.get_song_dir(), self.song_id)
        resources = self.all_resources()
        db.upsert_resources(
            resource.db_params(self.sync_meta_id, kind)
            for resource, kind in resources
            if resource
        )
        db.delete_resources(
            (self.sync_meta_id, kind) for resource, kind in resources if not resource
        )
        db.delete_image_dimensions((self.sync_meta_id,))
        db.upsert_image_dimensions(
            dimensions
            for resource, kind in resources
            if resource
            and (
                dimensions := resource.image_dimensions_db_params(
                    self.sync_meta_id, kind
                )
            )
        )
        db.delete_audio_details((self.sync_meta_id,))
        db.upsert_audio_details(
            details
            for resource, kind in resources
            if kind == db.ResourceKind.AUDIO
            and resource
            and (details := resource.audio_details_db_params(self.sync_meta_id))
        )
        db.delete_video_details((self.sync_meta_id,))
        db.upsert_video_details(
            video_details
            for resource, kind in resources
            if kind == db.ResourceKind.VIDEO
            and resource
            and (video_details := resource.video_details_db_params(self.sync_meta_id))
        )
        db.delete_text_details((self.sync_meta_id,))
        db.upsert_text_details(
            text_details
            for resource, kind in resources
            if kind == db.ResourceKind.TXT
            and resource
            and (text_details := resource.text_details_db_params(self.sync_meta_id))
        )
        db.delete_custom_meta_data((self.sync_meta_id,))
        db.upsert_custom_meta_data(
            db.CustomMetaDataParams(self.sync_meta_id, k, v)
            for k, v in self.custom_data.items()
        )

    @classmethod
    def upsert_many(cls, metas: list[SyncMeta]) -> None:
        db.upsert_sync_metas(meta.db_params() for meta in metas)
        db.reset_active_sync_metas(settings.get_song_dir())
        db.upsert_resources(
            file.db_params(meta.sync_meta_id, kind)
            for meta in metas
            for file, kind in meta.all_resources()
            if file
        )
        db.delete_resources(
            (meta.sync_meta_id, kind)
            for meta in metas
            for file, kind in meta.all_resources()
            if not file
        )
        db.delete_image_dimensions(meta.sync_meta_id for meta in metas)
        db.upsert_image_dimensions(
            dimensions
            for meta in metas
            for resource, kind in meta.all_resources()
            if resource
            and (
                dimensions := resource.image_dimensions_db_params(
                    meta.sync_meta_id, kind
                )
            )
        )
        db.delete_audio_details(meta.sync_meta_id for meta in metas)
        db.upsert_audio_details(
            details
            for meta in metas
            if meta.audio
            and (details := meta.audio.audio_details_db_params(meta.sync_meta_id))
        )
        db.delete_video_details(meta.sync_meta_id for meta in metas)
        db.upsert_video_details(
            video_details
            for meta in metas
            if meta.video
            and (video_details := meta.video.video_details_db_params(meta.sync_meta_id))
        )
        db.delete_text_details(meta.sync_meta_id for meta in metas)
        db.upsert_text_details(
            text_details
            for meta in metas
            if meta.txt
            and (text_details := meta.txt.text_details_db_params(meta.sync_meta_id))
        )
        db.delete_custom_meta_data(m.sync_meta_id for m in metas)
        db.upsert_custom_meta_data(
            db.CustomMetaDataParams(m.sync_meta_id, k, v)
            for m in metas
            for k, v in m.custom_data.items()
        )

    def delete(self) -> None:
        db.delete_sync_meta(self.sync_meta_id)

    @classmethod
    def delete_many(cls, ids: tuple[SyncMetaId, ...]) -> None:
        db.delete_sync_metas(ids)

    @classmethod
    def delete_many_in_folder(cls, folder: Path, ids: tuple[SyncMetaId, ...]) -> None:
        db.delete_sync_metas_in_folder(folder, ids)

    def resource(self, kind: db.ResourceKind) -> Resource | None:
        return next((r for r, k in self.all_resources() if k == kind), None)

    def all_resources(self) -> tuple[tuple[Resource | None, db.ResourceKind], ...]:
        return (
            (self.txt, db.ResourceKind.TXT),
            (self.audio, db.ResourceKind.AUDIO),
            (self.vocals, db.ResourceKind.VOCALS),
            (self.instrumental, db.ResourceKind.INSTRUMENTAL),
            (self.video, db.ResourceKind.VIDEO),
            (self.cover, db.ResourceKind.COVER),
            (self.background, db.ResourceKind.BACKGROUND),
        )

    def db_params(self) -> db.SyncMetaParams:
        return db.SyncMetaParams(
            sync_meta_id=self.sync_meta_id,
            song_id=self.song_id,
            usdb_mtime=self.usdb_mtime,
            path=self.path.as_posix(),
            mtime=self.mtime,
            meta_tags=str(self.meta_tags),
            pinned=self.pinned,
        )

    def synchronize_to_file(self) -> None:
        """Rewrite the file on disk and update the mtime."""
        with self.path.open("w", encoding="utf8") as file:
            json.dump(self, file, cls=SyncMetaEncoder, indent=SYNC_META_INDENT)
        self.mtime = utils.get_mtime(self.path)

    def txt_path(self) -> Path | None:
        if not self.txt or not self.txt.file:
            return None
        return self.path.parent / self.txt.file.fname

    def audio_path(self) -> Path | None:
        if not self.audio or not self.audio.file:
            return None
        return self.path.parent / self.audio.file.fname

    def vocals_path(self) -> Path | None:
        if not self.vocals or not self.vocals.file:
            return None
        return self.path.parent / self.vocals.file.fname

    def instrumental_path(self) -> Path | None:
        if not self.instrumental or not self.instrumental.file:
            return None
        return self.path.parent / self.instrumental.file.fname

    def video_path(self) -> Path | None:
        if not self.video or not self.video.file:
            return None
        return self.path.parent / self.video.file.fname

    def cover_path(self) -> Path | None:
        if not self.cover or not self.cover.file:
            return None
        return self.path.parent / self.cover.file.fname

    def background_path(self) -> Path | None:
        if not self.background or not self.background.file:
            return None
        return self.path.parent / self.background.file.fname


_RESOURCE_FILE_FIELDS = attrs.fields(ResourceFile)
_IMAGE_RESOURCE_FILE_FIELDS = attrs.fields(ResourceFileImage)
_AUDIO_RESOURCE_FILE_FIELDS = attrs.fields(ResourceFileAudio)
_VIDEO_RESOURCE_FILE_FIELDS = attrs.fields(ResourceFileVideo)
_TEXT_RESOURCE_FILE_FIELDS = attrs.fields(ResourceFileText)


def _resource_file_filter(attribute: attrs.Attribute[Any], value: Any) -> bool:
    return (
        attribute
        not in (
            _RESOURCE_FILE_FIELDS._is_in_sync,
            _IMAGE_RESOURCE_FILE_FIELDS._is_in_sync,
            _AUDIO_RESOURCE_FILE_FIELDS._is_in_sync,
            _VIDEO_RESOURCE_FILE_FIELDS._is_in_sync,
            _TEXT_RESOURCE_FILE_FIELDS._is_in_sync,
        )
        and (
            attribute
            not in (
                _IMAGE_RESOURCE_FILE_FIELDS.width,
                _IMAGE_RESOURCE_FILE_FIELDS.height,
            )
            or value is not None
        )
        and (
            attribute
            not in (
                _AUDIO_RESOURCE_FILE_FIELDS.duration,
                _AUDIO_RESOURCE_FILE_FIELDS.codec,
            )
            or value is not None
        )
        and (
            attribute
            not in (
                _VIDEO_RESOURCE_FILE_FIELDS.duration,
                _VIDEO_RESOURCE_FILE_FIELDS.codec,
            )
            or value is not None
        )
        and (
            attribute
            not in (
                _TEXT_RESOURCE_FILE_FIELDS.encoding,
                _TEXT_RESOURCE_FILE_FIELDS.newline,
            )
            or value is not None
        )
    )


_SYNC_META_FIELDS = attrs.fields(SyncMeta)
_SYNC_META_FILTER = attrs.filters.exclude(
    _SYNC_META_FIELDS.sync_meta_id, _SYNC_META_FIELDS.path, _SYNC_META_FIELDS.mtime
)


class SyncMetaEncoder(json.JSONEncoder):
    """Custom JSON encoder."""

    def default(self, o: Any) -> Any:
        if isinstance(o, Resource):
            dct = attrs.asdict(o.file, filter=_resource_file_filter) if o.file else {}
            if isinstance(o.file, ResourceFileText):
                if o.file.encoding is not None:
                    dct["encoding"] = o.file.encoding.value
                if o.file.newline is not None:
                    dct["newline"] = o.file.newline.value
            dct["status"] = o.status
            return dct
        if isinstance(o, MetaTags):
            return str(o)
        if isinstance(o, SyncMeta):
            dct = attrs.asdict(o, recurse=False, filter=_SYNC_META_FILTER)
            dct["version"] = SYNC_META_VERSION
            return dct
        if isinstance(o, CustomData):
            return o.inner()
        return super().default(o)
