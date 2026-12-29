// Properties of skse/DoroCollision/src/Scramble.h, checked on generated walks.
// Built and run by check_doro_foot_tilt.py with address and undefined-behaviour checks on.
#include "../../../skse/DoroCollision/src/Scramble.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <numbers>
#include <random>

namespace
{
	constexpr int kRounds = 4000;

	std::mt19937 rng{ 20261228 };

	float Between(float a_low, float a_high)
	{
		return std::uniform_real_distribution<float>{ a_low, a_high }(rng);
	}

	void Require(bool a_condition, const char* a_what, int a_round)
	{
		if (!a_condition) {
			std::fprintf(stderr, "FAIL (round %d): %s\n", a_round, a_what);
			std::exit(1);
		}
	}

	// Doro pushing into one direction at one speed, wriggling less than she needs to get away.
	struct Walk
	{
		float seconds = 1.0f / Between(20.0f, 144.0f);
		float speed = Between(20.0f, 700.0f);
		float heading = Between(0.0f, 2.0f * std::numbers::pi_v<float>);
		float pitch = Between(-0.82f, 0.82f);
		Scramble::Place place{ Between(-9000.0f, 9000.0f), Between(-9000.0f, 9000.0f), Between(-4000.0f, 4000.0f) };
		bool mayRear = true;
		Scramble scramble;

		std::optional<float> Push(float a_offset = 0.0f)
		{
			const float reach = speed * seconds;
			return scramble.Step(
				seconds, { place.x + a_offset, place.y, place.z }, reach * std::cos(heading), reach * std::sin(heading), pitch, mayRear);
		}

		std::optional<float> Wriggle() { return Push(Between(-10.0f, 10.0f)); }

		int FramesFor(float a_distance) const { return static_cast<int>(std::ceil(a_distance / (speed * seconds))); }
	};
}

int main()
{
	for (int round = 1; round <= kRounds; ++round) {
		{
			Walk walk;
			walk.Push();
			for (int frame = 0; frame < 300; ++frame) {
				walk.place.x += 1.1f * StallWatch::kProgress * std::max(walk.speed * walk.seconds / Scramble::kNotice, 0.5f);
				Require(!walk.Push(), "she tilts as usual while she gets on", round);
			}
		}
		{
			Walk walk;
			for (int frame = 0; frame < 300; ++frame) {
				Require(!walk.scramble.Step(walk.seconds, walk.place, 0.0f, 0.0f, walk.pitch, true), "she tilts as usual while she stands", round);
			}
			// Half a turn within the distance that counts as getting nowhere.
			const int turn = std::max(walk.FramesFor(Scramble::kNotice), 2);
			for (int frame = 0; frame < 4 * turn; ++frame) {
				walk.heading += std::numbers::pi_v<float> / turn;
				Require(!walk.Wriggle(), "she tilts as usual while she turns around on the spot", round);
			}
		}

		{
			Walk walk;
			walk.mayRear = false;
			const bool isTilted = std::abs(walk.pitch) > 0.5f * FootTilt::kSteepest;
			const int frames = walk.FramesFor(Scramble::kNotice) + 4 * walk.FramesFor(Scramble::kPatience) + 10;
			float last = walk.pitch;
			int held = 0;
			for (int frame = 0; frame < frames; ++frame) {
				if (const auto pitch = walk.Wriggle()) {
					Require(std::abs(*pitch) <= std::abs(last), "she only lies level where she must not rear", round);
					last = *pitch;
					++held;
				}
			}
			Require((held > 0) == isTilted, "a tilted Doro lies level where she must not rear, and a level one keeps still", round);
			Require(held <= walk.FramesFor(Scramble::kPatience) + 2, "she does not lie level for long when it does not help", round);
			Require(!walk.Wriggle(), "she tilts as usual after she has lain level", round);
		}

		Walk walk;
		const int notice = walk.FramesFor(Scramble::kNotice);
		for (int frame = 0; frame < notice - 1; ++frame) {
			Require(!walk.Wriggle(), "a posture is given its time before another one is tried", round);
		}
		// The first posture is the other one: level when she was tilted, or else nose up.
		const bool wasTilted = std::abs(walk.pitch) > 0.5f * FootTilt::kSteepest;
		bool rises = wasTilted && walk.pitch < 0.0f;
		const int patience = walk.FramesFor(Scramble::kPatience);
		float last = walk.pitch;
		int postures = 0;  // counted by the turns in between
		bool held = true;
		for (int frame = 0, late = 0; held; ++frame) {
			const auto pitch = walk.Wriggle();
			if (!pitch && postures == 0) {
				Require(++late <= 3, "getting nowhere is noticed", round);
				continue;
			}
			held = pitch.has_value();
			if (held) {
				Require(std::abs(*pitch - last) <= Scramble::kTurnRate * walk.seconds * 1.001f, "the tilt does not jump", round);
				Require(std::abs(*pitch) <= FootTilt::kSteepest, "no posture is steeper than the body's own limit", round);
				if (*pitch != last && (postures == 0 || (*pitch > last) != rises)) {
					Require(postures > 0 || (*pitch > last) == rises, "the first posture is the other one", round);
					rises = *pitch > last;
					++postures;
				}
				last = *pitch;
			}
			Require(frame <= 3 + (Scramble::kTries + 1) * (patience + 2), "the tries come to an end", round);
		}
		// From nose down, level and nose up are one movement.
		const int movements = Scramble::kTries - (wasTilted && walk.pitch > 0.0f ? 1 : 0);
		Require(postures == movements, "she changes between the postures", round);
		const int waits = 3 * patience + 10;
		for (int frame = 0; frame < waits; ++frame) {
			Require(!walk.Wriggle(), "she does not go on when no posture helped", round);
		}

		// Either way out of it starts over.
		if (round % 2 == 0) {
			walk.place.y += 2.0f * StallWatch::kProgress;
		} else {
			Require(!walk.scramble.Step(walk.seconds, walk.place, 0.0f, 0.0f, walk.pitch, true), "she tilts as usual once she stops", round);
		}
		bool again = false;
		for (int frame = 0; frame < notice + 3; ++frame) {
			again = walk.Push().has_value() || again;
		}
		Require(again, "the next obstacle is tried again", round);
		walk.place.y += 2.0f * StallWatch::kProgress;
		Require(!walk.Push(), "she tilts as usual as soon as she has got away", round);
	}

	std::puts("PASS");
	return 0;
}
