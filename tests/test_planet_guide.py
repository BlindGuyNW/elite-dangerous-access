"""Flies made-up ships to made-up ports by following the planet guide, and checks where they arrive."""
from __future__ import annotations

import math
import random
import unittest

from dataclasses import replace

from elite_access.enhanced_beacon.planet_guide import (
    PlanetFacts, PlanetGuide, arrival_angle_deg, horizon_distance_m,
)
from elite_access.i18n import use_language

DROMI = 2_950_575.5  # radius of Dromi 3 a, from the game


def _sub(a, b): return tuple(x - y for x, y in zip(a, b))
def _dot(a, b): return sum(x * y for x, y in zip(a, b))
def _size(a): return math.sqrt(_dot(a, a))
def _unit(a): return tuple(x / _size(a) for x in a)
def _cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


class Flight:
    """A ship in supercruise that turns towards the beacon as far as its turning speed allows."""

    def __init__(self, radius, height, around_deg, *, port_height=0.0, on_ground=None, nose_down_deg=20.0, roll_deg=0.0,
                 turn_deg_s=12.0, human=False):
        self.radius, self.on_ground, self.turn = radius, on_ground, math.radians(turn_deg_s)
        self.port = (0.0, 0.0, radius + port_height)
        a = math.radians(around_deg)
        self.pos = ((radius + height) * math.sin(a), 0.0, (radius + height) * math.cos(a))
        up = _unit(self.pos)
        level = (-math.cos(a), 0.0, math.sin(a))
        n = math.radians(nose_down_deg)
        self.fwd = _unit(tuple(level[i] * math.cos(n) - up[i] * math.sin(n) for i in range(3)))
        right = _unit(_cross(self.fwd, up))
        top, r = _cross(right, self.fwd), math.radians(roll_deg)
        self.top = tuple(top[i] * math.cos(r) + right[i] * math.sin(r) for i in range(3))
        # A human turns only while the beacon ticks: it falls silent within 6.5 degrees and starts again at 9.5.
        # The readings are a second old and a little wrong.
        self.human, self.turning, self.old, self.chance = human, True, None, random.Random(7)
        self.guide, self.time, self.said, self.stages, self.lowest = PlanetGuide(), 0.0, [], [], math.inf

    @property
    def height(self): return _size(self.pos) - self.radius

    @property
    def distance(self): return _size(_sub(self.port, self.pos))

    def seen(self, v):
        """A direction in space as right, forward, up of the ship."""
        return (_dot(v, _cross(self.fwd, self.top)), _dot(v, self.fwd), _dot(v, self.top))

    def step(self, dt=0.25):
        down = self.seen(_unit(tuple(-x for x in self.pos)))
        facts = PlanetFacts(self.radius, self.height, self.distance, 'Aitkins Hub', self.on_ground)
        ahead = self.seen(_unit(_sub(self.port, self.pos)))
        if self.human:
            down, ahead = (_unit(tuple(x + self.chance.gauss(0.0, 0.012) for x in v)) for v in (down, ahead))
            facts = replace(facts, distance_m=float(f'{facts.distance_m:.3g}'))
            if self.old is None or self.time - self.old[0] >= 1.0:
                self.old = (self.time, facts.height_m)
            facts = replace(facts, height_m=self.old[1])
        step = self.guide.update(facts, down, ahead, now=self.time)
        if step is None:
            raise AssertionError('the guide gave up')
        if step.text:
            self.said.append(step.text)
        if not self.stages or self.stages[-1] != step.stage:
            self.stages.append(step.stage)
        right = _cross(self.fwd, self.top)
        want = tuple(right[i] * step.vector[0] + self.fwd[i] * step.vector[1] + self.top[i] * step.vector[2] for i in range(3))
        angle = math.acos(max(-1.0, min(1.0, _dot(want, self.fwd))))
        off = math.degrees(angle)
        self.turning = off > (5.0 if self.turning else 9.5)
        if angle > 1e-6 and (self.turning or not self.human):
            share = min(1.0, self.turn * dt / angle)
            axis = tuple(want[i] - self.fwd[i] * _dot(want, self.fwd) for i in range(3))
            axis = _unit(axis) if _size(axis) > 1e-6 else self.top
            new = _unit(tuple(self.fwd[i] * math.cos(angle * share) + axis[i] * math.sin(angle * share) for i in range(3)))
            self.top = _unit(tuple(self.top[i] - new[i] * _dot(self.top, new) for i in range(3)))
            self.fwd = new
        speed = max(2_500.0, self.height / 12.0)  # supercruise gets slower near a planet, as in the recorded flight
        self.pos = tuple(self.pos[i] + self.fwd[i] * speed * dt for i in range(3))
        self.time += dt
        if self.guide.stage != 'descend':
            self.lowest = min(self.lowest, self.height)

    def fly(self, until, limit_s=1500.0):
        while not until(self):
            if self.time > limit_s:
                raise AssertionError(f'not there after {limit_s} s: height {self.height / 1e3:.0f} km, '
                                     f'port {self.distance / 1e3:.0f} km, stages {self.stages[-6:]}')
            self.step()
        return self

    @property
    def nose_down_deg(self): return -math.degrees(math.asin(_dot(self.fwd, _unit(self.pos))))


class PlanetGuideTests(unittest.TestCase):
    def _arrivals(self, human):
        """Fly every made-up approach down to the glide height."""
        for radius in (400_000.0, 1_200_000.0, DROMI, 6_000_000.0):
            for around in (0, 1, 10, 35, 60, 90, 130, 170, 179, 180):
                for height in (0.1, 0.3, 0.6, 1.5):
                    for nose, roll in ((20, 0), (-40, 170)):
                        f = Flight(radius, radius * height, around, nose_down_deg=nose, roll_deg=roll, human=human)
                        yield (radius, around, height, nose), f.fly(lambda f: f.height <= 25_000.0), radius * height

    def _good(self, f, start, steepest):
        return (f.stages[-1] == 'descend' and 20.0 <= f.nose_down_deg <= steepest and f.distance < 85_000.0
                and f.lowest > min(44_000.0, 0.9 * start) and len(f.stages) <= 5)

    def test_every_approach_arrives_at_a_good_angle_near_the_port(self):
        for case, f, start in self._arrivals(human=False):
            with self.subTest(case=case):
                self.assertTrue(self._good(f, start, 60.0), (f.nose_down_deg, f.distance, f.lowest, f.stages))

    def test_a_pilot_who_turns_only_to_the_ticks_arrives_well_too(self):
        results = [(case, self._good(f, start, 60.0), f) for case, f, start in self._arrivals(human=True)]
        poor = [(case, round(f.nose_down_deg), f.stages) for case, good, f in results if not good]
        self.assertLessEqual(len(poor), len(results) * 0.02, poor)

    def test_the_arrival_at_dromi_is_told_apart_as_it_really_was(self):
        """Heights and distances to Aitkins Hub from the flight on 2026-12-23."""
        for height_km, port_km, in_view in ((1731, 2780, True), (892, 1660, True), (546, 731, True), (1683, 2540, True),
                                            (1679, 4770, False), (1475, 3500, False), (1475, 3150, True), (1475, 7250, False)):
            with self.subTest(height_km=height_km, port_km=port_km):
                self.assertEqual(port_km * 1e3 < horizon_distance_m(DROMI, height_km * 1e3), in_view)
        self.assertAlmostEqual(arrival_angle_deg(DROMI, 1_731_000.0, 2_780_000.0), 19.5, delta=0.5)

    def test_station_in_space(self):
        # Behind the planet: around it, then straight there. The compass is right once it is in view.
        with use_language('en'):
            f = Flight(DROMI, DROMI, 175, port_height=2.0 * DROMI).fly(lambda f: f.distance < 100_000.0)
        self.assertEqual(f.stages, ['around', 'direct'])
        self.assertGreater(f.lowest, 400_000.0)
        self.assertEqual(len(f.said), 2)
        self.assertEqual(f.said[0], 'Aitkins Hub is on the far side of the planet')
        self.assertRegex(f.said[1], r'^Aitkins Hub in view, \d+(\.\d+)? megameters$')
        # In front of the planet or beside it: nothing to say and nothing to bend
        for around in (0, 40):
            f = Flight(DROMI, 3.0 * DROMI, around, port_height=DROMI).fly(lambda f: f.distance < 100_000.0)
            self.assertEqual((f.stages, f.said), (['direct'], []))

    def test_words_for_a_port_on_each_side(self):
        with use_language('en'):
            near = Flight(DROMI, 1_731_000.0, 34).fly(lambda f: f.height < 25_000.0)
            far = Flight(DROMI, 1_475_000.0, 150).fly(lambda f: f.height < 25_000.0)
        self.assertEqual(near.said, ['Aitkins Hub is on this side of the planet', 'Descend now'])
        self.assertEqual(far.said[0], 'Aitkins Hub is on the far side of the planet')
        self.assertRegex(far.said[1], r'^Aitkins Hub in view, 3\.\d megameters$')
        self.assertEqual(far.said[2:], ['Descend now'])

    def test_gives_up_when_the_numbers_do_not_fit(self):
        guide, ahead = PlanetGuide(), (0.0, 1.0, 0.0)
        good = PlanetFacts(DROMI, 1_000_000.0, 1_000_000.0, 'Port', True)
        self.assertIsNotNone(guide.update(good, ahead, ahead, now=0.0))
        for facts, down in ((None, ahead), (good, None), (PlanetFacts(DROMI, 0.0, 1.0), ahead),
                            (PlanetFacts(DROMI, 1_000_000.0, 9_000_000.0, 'Port', True), (0.0, -1.0, 0.0))):
            self.assertIsNone(guide.update(facts, down, ahead, now=1.0))
            self.assertIsNone(guide.stage)


if __name__ == '__main__':
    unittest.main()
