"""Check that the code can reach Earth Engine with the project in .env.

Run from the repo root: python -m pipeline.ee_check
"""

import os
import sys

import ee
from dotenv import load_dotenv

from pipeline.common import ROOT

COUNTY_BOX = [-80.36, 40.19, -79.69, 40.67]  # rough lon/lat box around the county
COLLECTION = "COPERNICUS/S2_SR_HARMONIZED"
START, END = "2024-06-01", "2024-09-01"  # END is exclusive


def main() -> None:
    load_dotenv(ROOT / ".env")
    if not os.environ.get("EE_PROJECT"):
        sys.exit("EE_PROJECT is not set. Add it to .env (see .env.example).")

    try:
        ee.Initialize(project=os.environ["EE_PROJECT"])
    except Exception as err:
        sys.exit(
            "Run earthengine authenticate with your personal Gmail, and check "
            f"the project is registered for Earth Engine.\nDetails: {err}"
        )

    box = ee.Geometry.Rectangle(COUNTY_BOX)
    count = (
        ee.ImageCollection(COLLECTION)
        .filterBounds(box)
        .filterDate(START, END)
        .size()
        .getInfo()
    )
    print(f"{COLLECTION}, {START} to {END}: {count} images")
    if count == 0:
        sys.exit("Connected, but found no images. Check the box and dates.")


if __name__ == "__main__":
    main()
