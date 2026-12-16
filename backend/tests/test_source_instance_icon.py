from api.serializers import serialize_source
from codena_models.database import KnowledgeSource


def test_serialized_source_carries_only_an_image_data_url():
    stored = {
        "data_url": "data:image/png;base64,iVBORw0KGgo=",
        "origin": "https://jira.example.org",
        "checked_at": "2026-12-16T12:00:00+00:00",
    }
    source = KnowledgeSource(id=1, name="Jira", type="Jira", instance_icon=stored)
    assert serialize_source(source)["instance_icon"] == stored["data_url"]

    for value in (
        None,
        {"data_url": None, "origin": "https://jira.example.org"},
        {"data_url": "data:text/html;base64,PGh0bWw+"},
        {"data_url": "https://jira.example.org/favicon.ico"},
        "data:image/png;base64,AA==",
    ):
        source.instance_icon = value
        assert serialize_source(source)["instance_icon"] is None
