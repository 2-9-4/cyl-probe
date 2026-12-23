"""Diagnostic travel routing around the fitted mandrel and radial layers."""
import math
import numpy as np
from scipy.spatial import cKDTree

from .geometry import COLLAR, LENGTH


class MandrelSweep:
    """Bound the upper surface within an X interval under any shaft angle.

    Only the fitted surface and nominal radial build are modeled. Chuck,
    cutter/nozzle body, residual shape errors and bead buildup require
    separate physical clearance review.
    """

    def __init__(self, crown, build_height):
        self.crown = crown
        model = crown.model
        x_frame = crown.frame[0]
        self.first,self.last = -COLLAR,LENGTH-COLLAR
        r_max = crown.radius+build_height
        center_transverse = max(
            math.hypot(*(model.center+t*crown.w)[1:]) for t in (self.first,self.last)
        )
        # A ring's shaft-parallel component is unchanged by rotation. Bound
        # X error from its axial and rotating transverse components separately.
        self.x_padding = (abs(x_frame[0])*r_max*math.hypot(crown.n[0],crown.b[0])
                          + math.hypot(*x_frame[1:])*(center_transverse+r_max))
        self.x_origin = crown.origin[0]+x_frame[0]*model.center[0]
        self.x_slope = x_frame[0]*crown.w[0]
        self.direction = model.axial_direction
        self.build_height = build_height

    def height(self, t):
        crown = self.crown
        center = crown.model.center+t*crown.w
        radius = crown.radius-crown.taper*max(0.,t)+self.build_height
        return crown.origin[2]+center[0]*crown.vertical_x+math.hypot(*center[1:])+radius

    def upper_z(self, from_x, to_x):
        lo,hi = sorted((from_x*self.direction,to_x*self.direction))
        first = max(self.first,(lo-self.x_origin-self.x_padding)/self.x_slope)
        last = min(self.last,(hi-self.x_origin+self.x_padding)/self.x_slope)
        if first>last:
            return None
        # On each side of the transition the bound is linear plus the
        # norm of an affine vector, so its maximum is at an endpoint.
        values = [self.height(first),self.height(last)]
        if first<0<last:
            values.append(self.height(0.))
        return max(values)

    def travel_z(self, start, end, global_z, margin):
        upper = self.upper_z(start[0],end[0])
        if upper is None:
            return global_z
        return min(global_z,max(start[2],end[2],upper)+margin)


def approx_travel_cost(start, target, limits, sweep, margin):
    da = abs((target[3]-start[3]+180.) % 360.-180.)
    xy = math.dist(start[:2],target[:2])
    if max(xy,da,abs(start[2]-target[2]))<1e-8:
        return 0.
    z = (sweep.travel_z(start,target,limits.safe_z,margin)
         if margin is not None else limits.safe_z)
    return xy/limits.xyz_speed+da/limits.a_speed+(2*z-start[2]-target[2])/limits.z_speed


def order_paths(paths, crown, nozzle_h, previous, limits, sweep, margin):
    """Choose the next nearby stroke endpoint and reverse the stroke as needed."""
    if len(paths)<2:
        return paths
    endpoints = np.asarray([(crown.point(*p[0],nozzle_h),crown.point(*p[-1],nozzle_h))
                            for p in paths]).reshape(-1,4)
    # Euclidean proximity cheaply proposes candidates across the A seam.
    # Refine against actual XY+A travel and the modeled Z clearance.
    radius = 180./(math.pi*limits.a_speed)
    angle = np.deg2rad(endpoints[:,3])
    points = np.column_stack((endpoints[:,:2]/limits.xyz_speed,
                              radius*np.cos(angle),radius*np.sin(angle)))
    live = np.arange(len(endpoints))
    available = np.ones(len(endpoints),dtype=bool)
    tree = cKDTree(points)
    start = endpoints[0].copy() if previous is None else previous
    if previous is None:
        start[2:] = limits.safe_z,limits.initial_a
    result = []
    for _ in paths:
        if len(live)>4*(len(paths)-len(result)):
            live = np.flatnonzero(available)
            tree = cKDTree(points[live])
        a = math.radians(start[3])
        query = (start[0]/limits.xyz_speed,start[1]/limits.xyz_speed,
                 radius*math.cos(a),radius*math.sin(a))
        k = min(16,len(live))
        while True:
            _,near = tree.query(query,k=k)
            choices = live[np.atleast_1d(near)]
            choices = choices[available[choices]]
            if len(choices):
                break
            k = min(2*k,len(live))
        index = min(choices,key=lambda i: (approx_travel_cost(start,endpoints[i],limits,sweep,margin),i))
        path = paths[index//2]
        result.append(path[::-1] if index%2 else path)
        available[index//2*2:index//2*2+2] = False
        shift = 360.*round((start[3]-endpoints[index,3])/360.)
        start = endpoints[index^1].copy()
        start[3] += shift
    return result
