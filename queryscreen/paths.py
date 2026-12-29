"""Location of the public Hop airdrop and Ethereum event inputs used by archived scripts.

Scripts look for ``aws-hop-sample/`` and ``hop-airdrop/`` under this directory.
Neither is stored in Git. The default is ``data/raw`` in this repository. To use a copy
elsewhere, set an absolute path, because a relative one depends on the current directory:

    export ACRIMP_RAW_DATA=/absolute/path/to/raw-data
"""
import os
from pathlib import Path

RAW_DATA = Path(os.environ.get('ACRIMP_RAW_DATA') or Path(__file__).resolve().parents[1] / 'data/raw')
