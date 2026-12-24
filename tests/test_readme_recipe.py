import json
from collections.abc import Callable
from pathlib import Path

import httpx
from doc_examples import example_containing

from mywhoosh_api_client import Client, CustomWorkout, Session
from mywhoosh_api_client._calendar import CALENDAR_CREATE_PATH
from mywhoosh_api_client._custom import CUSTOM_PATH
from mywhoosh_api_client._custom_write import CUSTOM_WRITE_PATH
from mywhoosh_api_client._session import MemorySessionStore

ACCESS = "secret-token"
DEVICE_ID = "00000000-0000-0000-0000-0000000000aa"
WHOOSH_ID = "whoosh-secret"


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> tuple[Client, httpx.Client]:
    store = MemorySessionStore()
    store.save(Session(device_id=DEVICE_ID, access_token=ACCESS, whoosh_id=WHOOSH_ID))
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    return Client(http_client=http_client, session_store=store), http_client


def test_readme_workout_example_creates_and_schedules() -> None:
    path = Path(__file__).parents[1] / "README.md"
    example = example_containing(path, "create_custom_workout")
    created_id = {"value": ""}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == CUSTOM_PATH:
            return httpx.Response(200, json={"status": True, "data": []})
        if request.method == "POST" and request.url.path == CUSTOM_WRITE_PATH:
            body = json.loads(request.content)
            workout = body["WorkoutsData"][0]
            created_id["value"] = str(workout["Id"])
            return httpx.Response(201, json={"status": True, "message": "ok", "display": False})
        if request.method == "POST" and request.url.path == CALENDAR_CREATE_PATH:
            body = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "status": True,
                    "code": 200,
                    "data": {
                        "TaskId": "calendar-1",
                        "TaskType": "E_Simple_Workout",
                        "TaskTypeId": created_id["value"],
                        "TaskName": body["TaskName"],
                        "TaskDescription": body["TaskDescription"],
                        "TaskStartedTimeEpoc": body["TaskStartedTimeEpoc"],
                        "TaskEndEpochTime": body["TaskEndEpochTime"],
                        "TaskState": "E_NotStarted",
                        "TSS": body["TSS"],
                        "SportMode": "E_Cycling",
                    },
                    "message": "ok",
                    "errors": [],
                },
            )
        raise AssertionError(request.url.path)

    client, http_client = _client(handler)
    namespace: dict[str, object] = {"client": client}
    exec(compile(example, "README.md", "exec"), namespace)  # noqa: S102
    created = namespace.get("created")
    assert isinstance(created, CustomWorkout)
    assert created.title == "Endurance"
    assert created.id == created_id["value"]
    client.close()
    http_client.close()
