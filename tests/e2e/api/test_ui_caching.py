"""The built UI's entry files must revalidate so a deploy loads its new hashed assets."""

from tests.e2e._api import ApiClient


def test_index_must_revalidate_so_deploys_load_new_hashed_assets(api_client: ApiClient) -> None:
    response = api_client.get("/")
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-cache"


def test_manifest_is_served_from_the_dist_root_without_caching(api_client: ApiClient) -> None:
    response = api_client.get("/manifest.webmanifest")
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-cache"
