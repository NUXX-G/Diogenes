from __future__ import annotations

from hands.system.windows import UWP_CONTENT, UWP_FRAME, content_pid


def test_la_ventana_de_una_app_de_la_store_es_de_la_app() -> None:
    assert content_pid(UWP_FRAME, 10, [("ApplicationFrameTitleBarWindow", 10), (UWP_CONTENT, 20)]) == 20


def test_sin_contenido_se_queda_el_marco_protegido() -> None:
    for hijos in ([], [(UWP_CONTENT, 10)], [(UWP_CONTENT, 0)], [("Otra", 20)]):
        assert content_pid(UWP_FRAME, 10, hijos) == 10


def test_una_ventana_normal_no_se_atribuye_a_otro_proceso() -> None:
    assert content_pid("Chrome_WidgetWin_1", 10, [(UWP_CONTENT, 20)]) == 10
