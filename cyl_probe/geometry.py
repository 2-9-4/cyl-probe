"""Joint shaft/mandrel geometry; no Klipper imports."""
from dataclasses import dataclass
import numpy as np

COLLAR = 15.0
LENGTH = 230.0
NOMINAL_RADIUS = 60.0
NOMINAL_TAPER_DEG = 5.0
NOMINAL_TAPER = np.tan(np.deg2rad(NOMINAL_TAPER_DEG))


def unit(v):
    v = np.asarray(v, dtype=float)
    return v / np.linalg.norm(v)


def basis(yaw, pitch):
    u = unit([1, yaw, pitch])
    n = unit([0, 0, 1] - u[2] * u)
    b = np.cross(n, u)
    return np.column_stack((u, b, n))


def rotate_local(p, a):
    """Rotate local row vectors around +u by A degrees."""
    p = np.asarray(p)
    c, s = np.cos(np.deg2rad(a)), np.sin(np.deg2rad(a))
    x, y, z = np.moveaxis(p, -1, 0)
    return np.stack((x, c*y-s*z, s*y+c*z), axis=-1)


@dataclass(frozen=True)
class Model:
    """Shaft reference X and p=[y,z,yaw,pitch,t,b,n,tilt_b,tilt_n,R,k]."""
    x: float
    p: np.ndarray
    axial_direction: int = 1

    @property
    def shaft_origin(self):
        return np.array([self.x, *self.p[:2]])

    @property
    def frame(self):
        return basis(*self.p[2:4])

    @property
    def center(self):
        return self.p[4:7]

    @property
    def direction(self):
        return unit([1, *self.p[7:9]])

    def radius(self, t):
        return self.p[9] - self.p[10]*np.maximum(0, t)

    def unrotate(self, points):
        points = np.asarray(points)
        local = (points[:, :3] - self.shaft_origin) @ self.frame
        return rotate_local(local, -points[:, 3])

    def coordinates(self, points):
        v = self.unrotate(points) - self.center
        t = v @ self.direction
        rho = np.linalg.norm(v - t[:, None]*self.direction, axis=1)
        return t, rho

    def residuals(self, points):
        t, rho = self.coordinates(points)
        return rho - self.radius(t)

    def point(self, t, phi, a):
        """Synthetic surface point at axial t, material azimuth phi, shaft A."""
        w = self.direction
        n = unit([0, 0, 1] - w[2]*w)
        b = np.cross(n, w)
        angle = np.deg2rad(phi)
        local = self.center + t*w + self.radius(t)*(np.cos(angle)*n + np.sin(angle)*b)
        return self.shaft_origin + rotate_local(local, a) @ self.frame.T

    def describe(self):
        return dict(
            shaft_origin_mm=self.shaft_origin.tolist(),
            shaft_direction=self.frame[:, 0].tolist(),
            transition_center_a0_mm=(self.shaft_origin+self.frame@self.center).tolist(),
            mandrel_direction_a0=(self.frame@self.direction).tolist(),
            radius_mm=float(self.p[9]),
            taper_deg=float(np.rad2deg(np.arctan(self.p[10]))),
            nominal_small_end_radius_mm=float(self.radius(LENGTH-COLLAR)),
            parameters=self.p.tolist(), shaft_reference_x_mm=float(self.x),
        )


def surface_length(s0, s1, a0, a1, radius, taper=NOMINAL_TAPER, height=0.0):
    """Ideal concentric path, constant radial layer height, linear S and A.
    Integrate using Gauss-Legendre quadrature; split at collar transition.
    """
    from numpy.polynomial.legendre import leggauss
    if not np.all(np.isfinite([s0,s1,a0,a1,radius,taper,height])):
        raise ValueError("nonfinite path")
    if not (0 <= s0 <= LENGTH and 0 <= s1 <= LENGTH and radius > 0 and taper >= 0 and height >= 0):
        raise ValueError("path outside nominal domain")
    if radius - taper*max(0, max(s0,s1)-COLLAR) + height <= 0:
        raise ValueError("nonpositive effective radius")
    ds, da = s1-s0, np.deg2rad(a1-a0)
    cuts = [0., 1.]
    if ds and 0 < (COLLAR-s0)/ds < 1:
        cuts.insert(1, (COLLAR-s0)/ds)
    nodes, weights = leggauss(8)
    total = 0.
    for lo, hi in zip(cuts, cuts[1:]):
        f = (lo+hi)/2 + (hi-lo)/2*nodes
        s = s0+f*ds
        r = radius-taper*np.maximum(0,s-COLLAR)+height
        dr = -taper*ds if s0+(lo+hi)/2*ds > COLLAR else 0.
        total += (hi-lo)/2 * np.dot(weights, np.sqrt(ds*ds+dr*dr+(r*da)**2))
    return float(total)
