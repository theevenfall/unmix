"""Start unMIX without a console window (Windows): what the shortcut runs, through
uvw (uv without a console), which runs a .pyw with pythonw. The page opens in its
own window; the server ends when no page is left (server._watch_pages) or with
the page's power button. Its output goes to the log file only.
"""

import os

os.environ.setdefault("STEM_REMOVER_OPEN", "1")

from stem_remover.quiet import hide_child_windows  # noqa: E402

hide_child_windows()

from stem_remover.launch import main  # noqa: E402

main()
