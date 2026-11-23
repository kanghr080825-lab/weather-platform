"""Reproducible artifact audit. Synthetic comparison is a test, not skill evidence."""
import json
from pathlib import Path
import pandas as pd
from adapter import decode_grib, align
from experiment import compare, save_versioned


def main():
    here=Path(__file__).resolve().parent
    path=here/'data/gfs_2026112300_f006_korea.grib2'
    site=pd.DataFrame([dict(site_id='133',latitude=36.37,longitude=127.37)])
    gfs,inventory=decode_grib(path,site)
    available=gfs.available_at.iloc[0]
    anchors=site.assign(time=available)
    frame=align(anchors,gfs,pd.DataFrame())
    frame['asos_TMP']=float('nan')
    result=compare(frame,['asos_TMP'],'2024-01-01T00:00Z','2025-01-01T00:00Z')
    result.update(artifact_id=14804734453,run_id=45149583308,
        source_branch='data/weather-observation-archive',source_commit='66497e3665e4ac148b797d52400f12bfa67dd3c9',
        sha256=gfs.source_sha256.iloc[0],available_at=str(available),
        valid_time=str(gfs.valid_time.iloc[0]),raw_messages=len(inventory),decoded_features=len(gfs),
        usable_features_at_download=int(frame[gfs.feature.tolist()].notna().sum().sum()),
        limits=['One GFS cycle, no historical GFS overlap with legacy 2016-2025 cohort.',
                'No 30-minute truth or calibrated colocated radar/satellite numeric inputs available.',
                'Valid time is more than three hours older than actual download availability.',
                'No GFS-fused model trained or deployed; no real performance improvement measured.'])
    save_versioned(here/'results/real_artifact_audit.json',json.dumps(result,indent=2,allow_nan=False))
    save_versioned(here/'results/decoded_daejeon.csv',gfs.to_csv(index=False))
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
