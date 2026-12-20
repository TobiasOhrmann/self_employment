import shutil
from pathlib import Path
from uuid import uuid4


def workspace(test):
    """Inherit workspace permissions, including in restricted Windows sessions."""
    root = Path(__file__).resolve().parent / f"tmp-{uuid4().hex}"
    root.mkdir()
    test.addCleanup(shutil.rmtree, root)
    return root
