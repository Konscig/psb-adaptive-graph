"""Application and seed package metadata."""

from pathlib import Path

from fastapi import APIRouter

from app import __version__

router = APIRouter(prefix="/api/v1")
_PROJECT_ROOT = Path(__file__).resolve().parents[4]


@router.get("/meta", tags=["meta"])
def meta() -> dict[str, object]:
    synthetic_manifest = _PROJECT_ROOT / "data" / "manifests" / "v1" / "synthetic.json"
    public_manifest = _PROJECT_ROOT / "data" / "manifests" / "v1" / "public.json"
    return {
        "api_version": "v1",
        "application_version": __version__,
        "pipeline_version": "1",
        "rules_version": "1",
        "seed_packages": {
            "synthetic": {"available": synthetic_manifest.is_file(), "manifest": str(synthetic_manifest.relative_to(_PROJECT_ROOT))},
            "public": {"available": public_manifest.is_file(), "manifest": str(public_manifest.relative_to(_PROJECT_ROOT))},
        },
    }
