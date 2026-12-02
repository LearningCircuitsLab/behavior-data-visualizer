"""Several data folders (e.g. /storage and /archive on the cluster), with the same structure."""

import shutil
from pathlib import Path

import pytest

from behavior_data_visualizer import data, main
from tests.conftest import SAMPLE_DATA, VISUAL_COT
from tests.test_unit.test_app import callback, project_dropdowns

ACV008_TRIALS = SAMPLE_DATA / VISUAL_COT[0] / "sessions" / "ACV008" / "ACV008.csv.gz"
SUMMARY = SAMPLE_DATA / VISUAL_COT[0] / "village01" / "sessions_summary.csv"


@pytest.fixture
def two_locations(tmp_path, monkeypatch):
    """
    "storage": the sample data. "archive": a project of its own
    (archived_project, mouse ACV008, with its sessions summary and a video),
    and a project with the same name as one of storage but another mouse.
    """
    storage = SAMPLE_DATA.resolve()
    archive = (tmp_path / "archive").resolve()
    mouse = archive / "archived_project" / "sessions" / "ACV008"
    mouse.mkdir(parents=True)
    shutil.copy(ACV008_TRIALS, mouse)
    (archive / "archived_project" / "village01").mkdir()
    shutil.copy(SUMMARY, archive / "archived_project" / "village01")
    other = archive / VISUAL_COT[0] / "sessions" / "OLD1"
    other.mkdir(parents=True)
    shutil.copy(ACV008_TRIALS, other / "OLD1.csv.gz")
    monkeypatch.setenv(data.DATA_PATHS_VARIABLE, f"{storage}:{tmp_path / 'missing'}:{archive}:{storage}")
    data.clear_cache()
    return storage, archive


def test_data_locations(two_locations):
    storage, archive = two_locations
    # in order, only those that exist, without repeats
    assert data.get_data_locations() == [storage, archive]
    assert data.get_data_path() == storage
    assert data.get_list_of_projects(archive) == ["archived_project", VISUAL_COT[0]]
    assert data.is_data_location(archive) and not data.is_data_location(archive / "archived_project")


def test_a_dropdown_per_data_folder_with_its_title(two_locations):
    storage, archive = two_locations
    app = main.app_builder()
    dropdowns = project_dropdowns(app)
    assert [[o["value"] for o in d.options] for d in dropdowns] == [
        data.get_list_of_projects(storage),
        ["archived_project", VISUAL_COT[0]],
    ]
    pickers = main.project_pickers(data.get_data_locations())
    titles = [c for c in pickers if isinstance(getattr(c, "children", None), str)]
    # the top folder of each (as "/storage" and "/archive" on the cluster), the full path when hovering
    assert [(t.children, t.title) for t in titles] == [
        (f"Projects in /{storage.parts[1]}", str(storage)),
        (f"Projects in /{archive.parts[1]}", str(archive)),
    ]


def test_location_names():
    storage, archive = Path("/storage/training_village"), Path("/archive/training_village")
    assert main.location_name(storage, [storage, archive]) == "/storage"
    assert main.location_name(archive, [storage, archive]) == "/archive"
    # two data folders under the same top folder: their full paths
    other = Path("/storage/old_village")
    assert main.location_name(other, [storage, other]) == "/storage/old_village"


def test_choosing_a_project_clears_the_other_dropdowns(two_locations):
    storage, archive = two_locations
    locations = data.get_data_locations()
    selected, values = main.chosen_project(
        {"type": "projects-dropdown", "index": 1}, [VISUAL_COT[0], "archived_project"], locations
    )
    assert selected == {"root": str(archive), "project": "archived_project"} and values == [None, "archived_project"]
    selected, values = main.chosen_project({"type": "projects-dropdown", "index": 1}, [None, None], locations)
    assert selected is None and values == [None, None]


def test_projects_with_the_same_name_stay_apart(two_locations):
    storage, archive = two_locations
    app = main.app_builder()
    mice = callback(app, "single-mouse-dropdown.options")
    assert mice({"root": str(storage), "project": VISUAL_COT[0]})[0] == [{"label": "ACV008", "value": "ACV008"}]
    assert mice({"root": str(archive), "project": VISUAL_COT[0]})[0] == [{"label": "OLD1", "value": "OLD1"}]
    loaded, status = callback(app, "mouse-data-loaded.data")({"root": str(archive), "project": VISUAL_COT[0]}, "OLD1")
    assert loaded == {"root": str(archive), "project": VISUAL_COT[0], "mouse": "OLD1"}
    assert status.startswith("2500 trials")
    # in memory: one entry per data folder
    data.load_mouse_data(*VISUAL_COT, storage)
    assert any(str(archive) in line for line in data.MICE.summary())
    assert any(str(storage) in line for line in data.MICE.summary())


def test_archived_mouse_settings_and_events(two_locations):
    _, archive = two_locations
    table = data.load_session_settings("archived_project", "ACV008", archive)
    assert len(table) == 11  # from the summary of the archive's project
    assert data.load_session_settings("archived_project", "ACV008").empty  # not in storage


def test_video_of_an_archived_project(two_locations):
    storage, archive = two_locations
    df = data.load_mouse_data("archived_project", "ACV008", archive)
    session = df[df["year_month_day"] == "2025-06-02"]
    session_date, trial = str(session["date"].iloc[0]), int(session["trial"].iloc[4])
    video = data.video_path("archived_project", "ACV008", "TwoAFC", session_date, archive)
    video.parent.mkdir(parents=True)
    video.write_bytes(b"archived video")
    app = main.app_builder()
    loaded = {"root": str(archive), "project": "archived_project", "mouse": "ACV008"}
    click = {"points": [{"customdata": ["ACV008", "TwoAFC", session_date, trial]}]}
    player, start = callback(app, "single-mouse-video.children")(click, None, loaded)
    assert player.src == f"/videos/1/archived_project/ACV008/{video.name}"  # 1: the archive
    assert start == {"time": data.seconds_of_trial(df, session_date, trial)}
    client = app.server.test_client()
    response = client.get(player.src)
    assert response.status_code == 200 and response.data == b"archived video"
    response.close()
    # not through the address of the other data folder
    other = client.get(f"/videos/0/archived_project/ACV008/{video.name}")
    assert other.status_code == 404 or other.mimetype == "text/html"
    other.close()
