"""Diagnostic travel routing around the fitted mandrel and radial layers."""
from bisect import bisect_right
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
        return (crown.origin[2]+center[0]*crown.vertical_x
                +math.hypot(*center[1:])+radius+crown.z_offset)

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


def approx_travel_cost(start, target, limits, sweep, margin, a_speed=None):
    da = abs((target[3]-start[3]+180.) % 360.-180.)
    xy = math.dist(start[:2],target[:2])
    if max(xy,da,abs(start[2]-target[2]))<1e-8:
        return 0.
    z = (sweep.travel_z(start,target,limits.safe_z,margin)
         if margin is not None else limits.safe_z)
    a_speed = limits.a_speed if a_speed is None else a_speed
    return xy/limits.xyz_speed+da/a_speed+(2*z-start[2]-target[2])/limits.z_speed


def ring_winding(path):
    """Return a signed turn for a monotonic, constant-station full ring."""
    station, start = path[0]
    end = path[-1][1]
    turn = end-start
    if not math.isclose(abs(turn),360.,rel_tol=0.,abs_tol=1e-7):
        return 0.
    if any(s!=station or (b-a)*turn<0
           for (s,a),(_,b) in zip(path,path[1:])):
        return 0.
    if path[-1][0]!=station:
        return 0.
    return turn


def shift_ring_seam(path, seam, turn):
    """Start at seam, splitting one segment if needed and retaining the turn."""
    station, initial = path[0]
    phase = (seam-initial)/turn
    offsets = [(angle-initial)/turn for _,angle in path]
    split = bisect_right(offsets,phase)
    angles = [seam]
    angles.extend(angle for _,angle in path[split:-1])
    angles.extend(angle+turn for _,angle in path[:split] if (angle-seam)/turn<0.)
    angles.append(seam+turn)
    return tuple((station,angle) for angle in angles)


def order_paths(paths, crown, nozzle_h, previous, limits, sweep, margin, a_speed=None):
    """Choose nearby stroke endpoints or a new seam on a full ring."""
    if len(paths)==1 and not ring_winding(paths[0]):
        return paths
    options = []
    path_ids = []
    ends = []
    for index,path in enumerate(paths):
        first = crown.point(*path[0],nozzle_h)
        last = crown.point(*path[-1],nozzle_h)
        turn = ring_winding(path)
        if turn:
            station, initial = path[0]
            for step in range(24):
                seam = initial+step*turn/24
                start = crown.point(station,seam,nozzle_h)
                end = start.copy()
                end[3] += turn*crown.model.axial_direction
                options.append((False,seam,turn,start))
                path_ids.append(index)
                ends.append(end)
        else:
            options.extend(((False,None,0.,first),(True,None,0.,last)))
            path_ids.extend((index,index))
            ends.extend((last,first))
    endpoints = np.asarray([option[3] for option in options])
    path_ids = np.asarray(path_ids)
    counts = np.bincount(path_ids)
    radius = 180./(math.pi*limits.a_speed)
    angle = np.deg2rad(endpoints[:,3])
    points = np.column_stack((endpoints[:,:2]/limits.xyz_speed,
                              radius*np.cos(angle),radius*np.sin(angle)))
    live = np.arange(len(endpoints))
    available = np.ones(len(paths),dtype=bool)
    remaining = len(endpoints)
    tree = cKDTree(points)
    start = endpoints[0].copy() if previous is None else previous
    if previous is None:
        start[2:] = limits.safe_z,limits.initial_a
    result = []
    for _ in paths:
        if len(live)>2*remaining:
            live = live[available[path_ids[live]]]
            tree = cKDTree(points[live])
        a = math.radians(start[3])
        query = (start[0]/limits.xyz_speed,start[1]/limits.xyz_speed,
                 radius*math.cos(a),radius*math.sin(a))
        k = min(16,len(live))
        while True:
            _,near = tree.query(query,k=k)
            choices = live[np.atleast_1d(near)]
            choices = choices[available[path_ids[choices]]]
            if len(choices):
                break
            k = min(2*k,len(live))
        index = min(choices,key=lambda i: (
            approx_travel_cost(start,endpoints[i],limits,sweep,margin,a_speed),i))
        path_id = path_ids[index]
        reverse,seam,turn,_ = options[index]
        path = paths[path_id]
        if seam is not None:
            path = shift_ring_seam(path,seam,turn)
        result.append(path[::-1] if reverse else path)
        available[path_id] = False
        remaining -= counts[path_id]
        shift = 360.*round((start[3]-endpoints[index,3])/360.)
        start = ends[index].copy()
        start[3] += shift
    return result
