from dataclasses import replace

from django.test import SimpleTestCase

from core.week_intervals import Interval, reconcile


MINUTE = 60_000
LOOP = ((49, 9), (49.003, 9), (49.003, 9.004), (49, 9.004), (49, 9))


class WeekIntervalTests(SimpleTestCase):
    hike = Interval(0, 30 * MINUTE, 1250, "hike", "health_gps", LOOP)

    def test_four_recordings_with_shift_noise_and_different_sampling(self):
        points = ((49, 9), (49.001, 9), (49.0031, 9), (49.003, 9.0041), (49, 9.004), (49, 9))
        observations = [self.hike]
        for offset, source in enumerate(("diary", "google", "track"), 1):
            observations.append(Interval(offset * MINUTE, (30 + offset) * MINUTE,
                                         1300, "walk", source, points))
        self.assertEqual(reconcile(observations[::-1]), ([self.hike], 3, False))

    def test_same_time_or_endpoints_do_not_prove_a_match(self):
        for points in (LOOP[::-1], tuple((lat, 18 - lon) for lat, lon in LOOP),
                       ((49, 9), (49.002, 9.002), (49.004, 9.004), (49.002, 9.002), (49, 9))):
            other = replace(self.hike, source="track", points=points)
            self.assertEqual(reconcile([other, self.hike]), ([self.hike, other], 0, False))

    def test_later_repeat_counts_again(self):
        repeat = replace(self.hike, start=self.hike.end, end=2 * self.hike.end)
        self.assertEqual(reconcile([self.hike, repeat]), ([self.hike, repeat], 0, False))

    def test_summary_is_an_estimate_and_independent_walk_survives(self):
        walk = replace(self.hike, source="health", mode="walk", points=())
        later = replace(walk, start=walk.end, end=2 * walk.end)
        self.assertEqual(reconcile([self.hike, walk, later]), ([self.hike, later], 0, True))

    def test_partial_recording_keeps_the_uncovered_distance(self):
        line = tuple((49 + i * .001, 9) for i in range(11))
        hike = replace(self.hike, points=line[3:8], meters=445)
        full = Interval(-20 * MINUTE, 50 * MINUTE, 1100, "walk", "google", line)
        accepted, duplicates, uncertain = reconcile([full, hike])
        self.assertEqual(duplicates, 1)
        self.assertTrue(uncertain)
        self.assertAlmostEqual(accepted[1].meters, 660)


    def test_incompatible_modes_need_spatial_evidence(self):
        car = replace(self.hike, source="diary", mode="car")
        self.assertEqual(reconcile([self.hike, car]), ([self.hike], 0, True))
        car = replace(car, points=())
        self.assertEqual(reconcile([self.hike, car]), ([self.hike, car], 0, False))


    def test_recorded_stroll_counts_as_tour_but_everyday_walking_does_not(self):
        diary = replace(self.hike, mode="walk", source="diary")
        stroll = replace(diary, source="health_gps")
        self.assertTrue(stroll.is_tour)
        self.assertFalse(diary.is_tour)
        self.assertFalse(replace(diary, source="google").is_tour)
        self.assertFalse(replace(stroll, mode="car").is_tour)
        summary = replace(stroll, source="health", points=())
        accepted, _, uncertain = reconcile([summary, diary])
        self.assertTrue(uncertain)
        self.assertEqual(len(accepted), 1)
        self.assertTrue(accepted[0].is_tour)
        self.assertEqual(accepted[0].meters, diary.meters)
