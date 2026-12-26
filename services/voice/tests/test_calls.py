"""Whether another program is using the microphone, from what Windows keeps about it."""

from thea_voice.input.calls import Use, called, on_a_call

HOUR = 3600.0
NOW = 100 * HOUR


def use(program: str, *, started: float = NOW - 60, stopped: float = 0) -> Use:
    return Use(program, started, stopped)


def test_a_program_that_has_the_microphone_now_is_a_call() -> None:
    assert on_a_call([use("C:#Program Files#Zoom#bin#Zoom.exe")], NOW)
    assert on_a_call([use("MSTeams_8wekyb3d8bbwe")], NOW)


def test_one_that_has_let_go_of_it_is_not() -> None:
    assert not on_a_call([use("C:#Zoom.exe", stopped=NOW - 10)], NOW)
    assert not on_a_call([], NOW)


def test_neither_is_she_herself_nor_what_always_listens() -> None:
    assert not on_a_call([use("H:#thea#.venv#Scripts#python.exe"), use("C:#EdgeWebView#msedgewebview2.exe")], NOW)
    assert not on_a_call([use("C:#NVIDIA Broadcast.exe", started=NOW - 9 * HOUR)], NOW)


def test_the_program_has_a_name_to_show() -> None:
    assert called("C:#Users#x#AppData#Local#Discord#app-1.0.9275#Discord.exe") == "Discord"
    assert called("MSTeams_8wekyb3d8bbwe") == "MSTeams"
