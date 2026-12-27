// Properties of skse/DoroCollision/src/StallWatch.h, checked on generated walks.
// Built and run by check_doro_stall_watch.py with address and undefined-behaviour checks on.
#include "../../../skse/DoroCollision/src/StallWatch.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <numbers>
#include <random>

namespace
{
	constexpr int kRounds = 2000;
	constexpr float kUsualSpeed = 243.0f;  // Doro's run, measured in the game

	std::mt19937 rng{ 20261227 };

	double Pick(double a_low, double a_high)
	{
		return std::uniform_real_distribution<double>{ a_low, a_high }(rng);
	}

	void Require(bool a_condition, const char* a_what, int a_round)
	{
		if (!a_condition) {
			std::fprintf(stderr, "FAIL (round %d): %s\n", a_round, a_what);
			std::exit(1);
		}
	}

	StallWatch::Place At(double a_x, double a_y, double a_z = 0.0)
	{
		return { static_cast<float>(a_x), static_cast<float>(a_y), static_cast<float>(a_z) };
	}

	// How fast she is able to run changes while she walks: spells slow her down and wear off,
	// and she speeds up when the player is far away.
	class Ability
	{
	public:
		float At(double a_time) const { return a_time < _change ? _before : _after; }

		// How far she could have run.
		double Until(double a_time) const { return _before * std::min(a_time, _change) + _after * std::max(a_time - _change, 0.0); }

	private:
		float _before = static_cast<float>(Pick(10.0, 700.0));
		float _after = static_cast<float>(Pick(10.0, 700.0));
		double _change = Pick(0.0, 3.0);
	};

	// Steps the watch from a_from for a_seconds and returns when it first reported, or -1.
	template <class PlaceAt, class SpeedAt>
	double FirstReport(StallWatch& a_watch, double a_from, double a_seconds, double a_longestStep, PlaceAt&& a_placeAt, SpeedAt&& a_speedAt)
	{
		for (double now = a_from; now <= a_from + a_seconds; now += Pick(0.004, a_longestStep)) {
			if (a_watch.Step(now, a_placeAt(now - a_from), true, a_speedAt(now - a_from))) {
				return now;
			}
		}
		return -1.0;
	}

	float AsUsual(double)
	{
		return kUsualSpeed;
	}

	void ReportsABlockedWalk(int a_round)
	{
		StallWatch watch;
		const double start = Pick(0.0, 1e6);
		const double step = Pick(0.005, 0.1);
		const double reach = Pick(0.0, StallWatch::kProgress / 2.0);  // wriggles within a circle
		const double x = Pick(-1e5, 1e5);
		const double y = Pick(-1e5, 1e5);
		const auto wriggle = [&](double) {
			const double way = Pick(0.0, 2.0 * std::numbers::pi);
			const double far = Pick(0.0, reach * 0.99);
			return At(x + far * std::cos(way), y + far * std::sin(way));
		};
		const double first = FirstReport(watch, start, 5.0, step, wriggle, AsUsual);
		Require(first - start >= StallWatch::kPatience, "reported a walk before the patience ran out", a_round);
		Require(first - start <= StallWatch::kPatience + step, "reported a blocked walk late", a_round);

		const double second = FirstReport(watch, first + step, 5.0, step, wriggle, AsUsual);
		Require(second - first >= StallWatch::kReminder, "reported the same walk again too soon", a_round);
		Require(second - first <= StallWatch::kReminder + 2.0 * step, "did not report a walk that stays blocked", a_round);

		// Blocked again somewhere else.
		watch.Step(second + step, At(x + 2.0 * StallWatch::kProgress, y), true, kUsualSpeed);
		const auto elsewhere = [&](double) { return At(x + 2.0 * StallWatch::kProgress, y); };
		const double third = FirstReport(watch, second + 2.0 * step, 5.0, step, elsewhere, AsUsual);
		Require(third - second <= StallWatch::kPatience + 3.0 * step, "reported another place late", a_round);
	}

	void ReportsABlockedWalkAtAnySpeed(int a_round)
	{
		StallWatch watch;
		const Ability able;
		const double start = Pick(0.0, 1e6);
		const double step = Pick(0.005, 0.1);
		const auto stay = [](double) { return At(0.0, 0.0); };
		const double report = FirstReport(watch, start, 20.0, step, stay, [&](double a_time) { return able.At(a_time); }) - start;
		const double tolerance = 700.0 * step;  // her speed may change within a step
		Require(report >= StallWatch::kPatience, "reported before the patience ran out at another speed", a_round);
		Require(able.Until(report) >= StallWatch::kUnhindered - tolerance, "reported before she could have run far enough", a_round);
		Require(report <= StallWatch::kPatience + step || able.Until(report - step) <= StallWatch::kUnhindered + tolerance,
			"reported a blocked walk late at another speed", a_round);
	}

	void IgnoresProgress(int a_round)
	{
		StallWatch watch;
		const Ability able;
		const double way = Pick(0.0, 2.0 * std::numbers::pi);
		const double climb = Pick(-0.5, 0.5);
		const double start = Pick(0.0, 1e6);
		// Uphill or along a rock she walks slower than she could.
		const double share = Pick(0.25, 1.0);
		const double report = FirstReport(
			watch, start, 20.0, 0.05,
			[&](double a_time) {
				const double gone = share * able.Until(a_time);
				return At(gone * std::cos(way), gone * std::sin(way), climb * gone);
			},
			[&](double a_time) { return able.At(a_time); });
		Require(report < 0.0, "reported a walk that makes progress", a_round);
	}

	void StartsOverAfterAPause(int a_round)
	{
		StallWatch watch;
		const double start = Pick(0.0, 1e6);
		const double step = Pick(0.005, 0.1);
		const double walked = Pick(0.0, StallWatch::kPatience * 0.95);
		const auto stay = [](double) { return At(0.0, 0.0); };
		Require(FirstReport(watch, start, walked, step, stay, AsUsual) < 0.0, "reported before the patience ran out", a_round);

		double again;
		if (Pick(0.0, 1.0) < 0.5) {  // stands, for however short a time
			watch.Step(start + walked + 0.001, At(0.0, 0.0), false, kUsualSpeed);
			again = start + walked + 0.002;
		} else {  // no steps at all, as during an animation that moves the body
			again = start + walked + StallWatch::kLongestStep + Pick(0.001, 10.0);
		}
		const double report = FirstReport(watch, again, 5.0, step, stay, AsUsual);
		Require(report - again >= StallWatch::kPatience, "counted the time before the pause", a_round);
	}
}

int main()
{
	for (int round = 0; round < kRounds; ++round) {
		ReportsABlockedWalk(round);
		ReportsABlockedWalkAtAnySpeed(round);
		IgnoresProgress(round);
		StartsOverAfterAPause(round);
	}
	std::puts("PASS");
}
