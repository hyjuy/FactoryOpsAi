import tempfile
import unittest
from pathlib import Path

import h5py
import numpy as np

from experiments.b01_oes_inventory import audit


class InventoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raw = Path(tmp.name)
        self.csv = self.raw / "fdc.csv"
        self.csv.write_text("day,wafer,si_etch_um\n2024-07-02,1,\n2024-07-02,2,42\n")
        self.path = self.raw / "Day_2024_07_02.nc"
        with h5py.File(self.raw / "Dictionary_OES.nc", "w") as f:
            f["data"] = [1., 2., np.nan]

    def add(self, name="Wafer_01", times=(1., 2.), waves=(3., 4.), codes=((0, 1), (1, 0))):
        with h5py.File(self.path, "a") as f:
            g = f.create_group(name)
            g["times"], g["wavelengths"], g["data"] = times, waves, codes

    def test_depth_and_extra(self):
        self.add()
        self.add("Wafer_02")
        self.add("Wafer_03")
        days, rows = audit(self.raw, self.csv)
        self.assertEqual((days[0]["matched"], days[0]["depth"], days[0]["extra"]), (2, 1, 1))
        self.assertFalse(rows[0]["depth_valid"])
        self.assertFalse(rows[-1]["fdc"])

    def test_partial_missing_corrupt(self):
        for state in ("missing", "partial", "corrupt"):
            if state == "partial":
                self.path.with_suffix(".nc.part").write_bytes(b"partial")
            if state == "corrupt":
                self.path.write_bytes(b"broken")
            self.assertEqual(audit(self.raw, self.csv)[1][0]["status"], state)

    def test_axes_shape_and_signal(self):
        self.add(times=(2., 2.), waves=(3., np.nan), codes=((1, 2),))
        self.add("Wafer_02", codes=((1, 2), (3, 0)))
        days, rows = audit(self.raw, self.csv)
        self.assertEqual(rows[0]["status"], "time+wavelength+shape")
        self.assertEqual(rows[1]["invalid_codes"], 2)
        self.assertEqual(days[0]["matched"], 0)

    def test_duplicates_and_missing_group(self):
        self.add()
        self.add("Wafer_1")
        self.assertEqual([r["status"] for r in audit(self.raw, self.csv)[1]],
                         ["duplicate", "missing_group"])
        with self.csv.open("a") as stream:
            stream.write("2024-07-02,1,42\n")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            audit(self.raw, self.csv)
