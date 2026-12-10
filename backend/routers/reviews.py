"""Public Google reviews proxy.

Returns only real data from the Google Places API (New). When the API key or
place id is not configured, or Google is unreachable, it returns an empty
state so the frontend can show a plain "Review us on Google" link instead of
inventing testimonials.
"""
import os
import time
from typing import Any, Dict

import httpx
from fastapi import APIRouter

router = APIRouter(tags=["reviews"])

_CACHE: Dict[str, Any] = {"at": 0.0, "data": None}
_TTL_SECONDS = 6 * 60 * 60


def _empty(place_id: str = "") -> Dict[str, Any]:
    review_url = os.getenv("GOOGLE_REVIEW_URL", "").strip()
    if not review_url and place_id:
        review_url = f"https://search.google.com/local/writereview?placeid={place_id}"
    return {"configured": bool(place_id), "rating": None, "total": 0, "reviews": [], "review_url": review_url}


@router.get("/reviews/google")
async def google_reviews():
    api_key = os.getenv("GOOGLE_PLACES_API_KEY", "").strip()
    place_id = os.getenv("GOOGLE_PLACE_ID", "").strip()
    if not api_key or not place_id:
        return _empty(place_id)

    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["at"] < _TTL_SECONDS:
        return _CACHE["data"]

    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.get(
                f"https://places.googleapis.com/v1/places/{place_id}",
                headers={
                    "X-Goog-Api-Key": api_key,
                    "X-Goog-FieldMask": "rating,userRatingCount,reviews,googleMapsUri",
                },
            )
        resp.raise_for_status()
        body = resp.json()
    except Exception:
        return _CACHE["data"] or _empty(place_id)

    reviews = []
    for r in body.get("reviews", [])[:6]:
        text = ((r.get("text") or {}).get("text") or "").strip()
        if not text or int(r.get("rating") or 0) < 4:
            continue
        reviews.append({
            "author": (r.get("authorAttribution") or {}).get("displayName") or "Google user",
            "rating": int(r.get("rating") or 5),
            "text": text[:400],
            "when": r.get("relativePublishTimeDescription") or "",
        })

    data = {
        "configured": True,
        "rating": body.get("rating"),
        "total": body.get("userRatingCount") or 0,
        "reviews": reviews,
        "review_url": _empty(place_id)["review_url"],
        "maps_url": body.get("googleMapsUri") or "",
    }
    _CACHE.update(at=now, data=data)
    return data
