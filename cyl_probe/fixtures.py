"""Dry planning and reproducible synthetic point-contact fixture."""
import numpy as np
from .geometry import Model, NOMINAL_RADIUS, NOMINAL_TAPER, NOMINAL_TAPER_DEG

STATIONS = (-12.5, -10., -5., 0., 5., 30., 75., 135., 200.)
ANGLES = (0.,90.,180.,270.)
FRACTIONS = (-.50,-.33,-.17,0.,.17,.33,.50)
PLAN_FRACTIONS = (-.50,-.17,0.,.17,.50)


def plan(seed, fast_scan=False):
    """Nominal scan points with predicted crown height; NOT motion commands."""
    x,y,z = seed
    for a in ANGLES:
        for index,t in enumerate(STATIONS):
            if fast_scan and index not in (0,1,3,6,7,8):
                continue
            r = 60-NOMINAL_TAPER*max(0,t)
            sparse = fast_scan and index not in (0,1,6)
            for f in ((-.5,0.,.5) if sparse else PLAN_FRACTIONS):
                dy = r*f
                yield (x+t,y+dy,z+np.sqrt(r*r-dy*dy),a)


def synthetic(seed_center=(115,150,75), seed=7, noise=.008, concentric=False, *,
              radius_mm=NOMINAL_RADIUS, taper_deg=NOMINAL_TAPER_DEG):
    x,y,z = seed_center
    p = np.array([y+.7,z-.9,.014,-.009,1.3,.8,-.5,.004,-.006,
                  radius_mm,np.tan(np.deg2rad(taper_deg))])
    if concentric:
        p[5:9] = 0
    truth = Model(x,p)
    rng = np.random.default_rng(seed)
    samples = []
    for a in ANGLES:
        for t in STATIONS:
            for f in FRACTIONS:
                # Generate actual material points near the upward crown.
                phi = a + np.rad2deg(np.arcsin(f))
                point = truth.point(t,phi,a)
                point[2] += rng.normal(0,noise)
                samples.append([*point,a])
    return truth, np.asarray(samples)
