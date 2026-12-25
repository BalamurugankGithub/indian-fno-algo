from fastapi.testclient import TestClient

from app import main


client = TestClient(main.app)


def test_paper_position_expiry_review_endpoint_returns_open_reviews(monkeypatch):
    class FakeRepository:
        def list_expiry_reviews(self, *, account_id, open_only):
            assert account_id == "paper-account"
            assert open_only is True
            return [{
                "review_id": 1,
                "account_id": "paper-account",
                "status": "OPEN_REVIEW",
                "position_status": "OPEN",
            }]

    monkeypatch.setattr(main, "PaperTradingRepository", FakeRepository)
    response = client.get(
        "/api/v1/paper/expiry-reviews",
        params={"account_id": "paper-account"},
    )

    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["reviews"][0]["status"] == "OPEN_REVIEW"
