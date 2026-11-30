"""Check the isolated Worker settings layout; no game input or network requests."""
import json
import tempfile
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

from cennik.collector.desktop import CollectorWindow
from cennik.worker.agent import WorkerAgent


def main():
    with tempfile.TemporaryDirectory(prefix="cennik-trading-ui-") as directory:
        agent = WorkerAgent(Path(directory))
        game = Path(directory) / "game"
        game.mkdir()
        agent.settings.update(game_root=str(game), paused=True)
        agent.manifest = {"any_character": True, "clients": []}
        agent.start = lambda: None
        agent.cycle.backend = SimpleNamespace(windows=lambda _: [])
        app = CollectorWindow(agent, worker=True, background=True)
        try:
            app.root.withdraw()
            app.cycle_dialog()
            dialog = next(w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel))
            dialog.geometry("740x750-20000-20000")
            def widgets(parent):
                for child in parent.winfo_children():
                    yield child
                    yield from widgets(child)
            app.root.update()
            children = list(widgets(dialog))
            button = next(w for w in children if w.winfo_class() == "TButton"
                          and w.cget("text") == "Настройки клавиш и интервалов…")
            button.invoke()
            app.root.update()
            toggles = [w for w in children if w.winfo_class() == "TCheckbutton"]
            assert not any("торговые" in w.cget("text") for w in toggles)
            assert not agent.cycle.settings.get('auto_trade',False)
            assert any(w.winfo_class()=="TButton" and w.cget("text")=="Подключить торговлю" for w in children)
            combos = [w for w in children if w.winfo_class() == "TCombobox"]
            assert any("Системный ввод · активное окно" in w.cget("values") for w in combos)
            assert any(w.get()=="Автоматически" for w in combos)
            canvas = next(w for w in children if w.winfo_class() == "Canvas")
            assert canvas.cget("scrollregion")
            for combo in combos:
                if combo.winfo_ismapped():
                    assert combo.winfo_x()+combo.winfo_width() <= combo.master.winfo_width()
            print(json.dumps({"dialog": "passed", "trade_default": False,
                              "input_modes": 3, "scrollable": True}))
        finally:
            app.quit()


if __name__ == "__main__":
    main()
