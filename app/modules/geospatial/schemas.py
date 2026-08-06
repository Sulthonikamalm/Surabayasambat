from pydantic import BaseModel


class GeocodeCandidate(BaseModel):
    query: str
    normalized_query: str
    display_name: str
    latitude: float
    longitude: float
    provider: str
    match_type: str | None = None
    administrative_boundary: str | None = None
    confidence: float | None = None
