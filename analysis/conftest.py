"""저장소 루트에서 `pytest analysis`로 실행해도 analysis/ 안의 모듈을 import할 수 있게 한다."""
import sys
from pathlib import Path

ANALYSIS_DIR = Path(__file__).resolve().parent
if str(ANALYSIS_DIR) not in sys.path:
    sys.path.insert(0, str(ANALYSIS_DIR))
