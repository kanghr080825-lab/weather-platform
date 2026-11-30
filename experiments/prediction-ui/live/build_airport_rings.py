"""Build airport radar rings from the same official geolocation grid as the frozen models."""
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
from netCDF4 import Dataset
from airport_registry import AIRPORTS

HERE = Path(__file__).resolve().parent


def build(path):
    raw = Path(path).read_bytes()
    expected = json.loads((HERE/'provenance.json').read_text())['coordinate_sha256']
    assert hashlib.sha256(raw).hexdigest() == expected
    with Dataset('coordinates', memory=raw) as nc:
        lat = np.asarray(nc['lat'][:]); lon = np.asarray(nc['lon'][:])
    assert lat.shape == lon.shape == (2881, 2305)
    assert abs(float(lat[1680, 1120])-38) < .02 and lat[0, 1120] < lat[-1, 1120]
    rings = {}
    for airport in AIRPORTS:
        # Exact great-circle distance in the original native grid orientation.
        a, b = np.deg2rad(lat), np.deg2rad(airport['latitude'])
        h = np.sin((a-b)/2)**2+np.cos(a)*np.cos(b)*np.sin(np.deg2rad(lon-airport['longitude'])/2)**2
        y, x = np.unravel_index(np.argmin(h), h.shape)
        yy, xx = np.mgrid[max(0,y-135):min(2881,y+136), max(0,x-135):min(2305,x+136)]
        a = np.deg2rad(lat[yy,xx])
        h = np.sin((a-b)/2)**2+np.cos(a)*np.cos(b)*np.sin(np.deg2rad(lon[yy,xx]-airport['longitude'])/2)**2
        km = 2*6371.0088*np.arcsin(np.sqrt(np.minimum(h,1)))
        for radius in [10,30,50]:
            rings[f"{airport['id']}_{radius}"] = (yy*2305+xx)[km<=radius].ravel().astype('int32')
    np.savez_compressed(HERE/'rings.npz', **rings)
    report = {'coordinate_sha256': expected, 'target_registry_version': 'airbases-12-v1',
        'airport_catalog_sha256': hashlib.sha256((HERE/'airports.json').read_bytes()).hexdigest(),
        'native_orientation': 'south-to-north; C-order x-fastest', 'ring_counts': {k: len(v) for k,v in rings.items()}}
    (HERE/'airport-rings-provenance.json').write_text(json.dumps(report,indent=2))
    print('Verified official grid; generated 36 air base rings.')

if __name__ == '__main__': build(sys.argv[1])
