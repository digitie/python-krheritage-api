from __future__ import annotations

from pydantic import Field, field_validator

from krheritage.codes import KoglLicense, Lang
from krheritage.models.base import KrHeritageModel


class MediaImage(KrHeritageModel):
    image_url: str
    description: str | None = None
    license: KoglLicense | None = None


class HeritageImage(KrHeritageModel):
    """One image row of ``SearchImageOpenapi.do`` (국가유산 이미지 목록).

    The live response puts every image of a heritage record inside a single
    ``<item>`` as repeated ``sn``/``imageNuri``/``imageUrl``/``ccimDesc`` runs
    (fixture ``tests/fixtures/image_list_11_0000010000000_11.xml``).

    ``image_nuri`` is kept verbatim (``A/F``·``B/F``·``C/F``·``D/F`` observed on
    2026-11-29). The provider does not map it to a 공공누리 type: no public
    code table for ``imageNuri`` has been confirmed, and guessing a license is
    worse than passing the raw value through.
    """

    sn: int | None = None
    image_url: str = Field(alias="imageUrl", min_length=1)
    image_nuri: str | None = Field(default=None, alias="imageNuri")
    description: str | None = Field(default=None, alias="ccimDesc")

    @field_validator("sn", mode="before")
    @classmethod
    def _parse_sn(cls, value: object) -> object:
        if isinstance(value, str):
            text = value.strip()
            return int(text) if text.isdecimal() else None
        return value

    @field_validator("image_nuri", "description", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class MediaVideo(KrHeritageModel):
    title: str
    video_url: str
    duration_sec: int | None = None
    license: KoglLicense | None = None


class Narration(KrHeritageModel):
    lang: Lang
    audio_url: str
    transcript: str | None = None
