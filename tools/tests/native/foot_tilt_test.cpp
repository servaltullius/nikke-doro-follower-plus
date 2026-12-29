// Properties of skse/DoroCollision/src/FootTilt.h, checked on generated frames.
// Built and run by check_doro_foot_tilt.py with address and undefined-behaviour checks on.
#include "../../../skse/DoroCollision/src/FootTilt.h"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <optional>
#include <random>

namespace
{
	constexpr int kRounds = 20000;

	std::mt19937 rng{ 20261228 };

	int Pick(int a_low, int a_high)
	{
		return std::uniform_int_distribution<int>{ a_low, a_high }(rng);
	}

	void Require(bool a_condition, const char* a_what, int a_round)
	{
		if (!a_condition) {
			std::fprintf(stderr, "FAIL (round %d): %s\n", a_round, a_what);
			std::exit(1);
		}
	}

	float PickTilt(float a_limit)
	{
		return std::uniform_real_distribution<float>{ -a_limit, a_limit }(rng);
	}

	// What the game's foot IK does with the body's tilt in one call.
	enum class FootIk
	{
		kTilts,         // takes the tilt over, however steep the ground is
		kHandsBack,     // tells the body to tilt by itself
		kReturnsEarly,  // touches nothing
		kNotCalled      // Doro is out of sight
	};

	struct Body
	{
		std::uint8_t tiltsItself = 1;
		float pitch = 0.0f;
	};

	void Place(FootTilt& a_tilt, Body& a_body, FootIk a_footIk, std::optional<float> a_held, int a_round)
	{
		if (a_footIk == FootIk::kNotCalled) {
			return;
		}
		const float before = a_body.pitch;
		const float ground = PickTilt(3.2f);
		const bool answer = Pick(0, 1) != 0;
		const bool placed = a_tilt.Place(a_body.tiltsItself, a_body.pitch, a_held, [&]() {
			if (a_footIk == FootIk::kTilts) {
				a_body = { 0, ground };
			} else if (a_footIk == FootIk::kHandsBack) {
				a_body.tiltsItself = 1;
			}
			return answer;
		});
		Require(placed == answer, "the game gets the answer of its foot IK", a_round);
		if (a_held) {
			Require(a_body.pitch == *a_held && !a_body.tiltsItself, "a held tilt goes before the foot IK and the body", a_round);
		} else if (a_footIk == FootIk::kTilts) {
			Require(a_body.pitch == FootTilt::Limit(ground), "the foot IK tilts the body up to the limit", a_round);
			Require(!a_body.tiltsItself, "the body leaves the tilt to the foot IK", a_round);
		} else {
			Require(a_body.pitch == before, "a foot IK that does not tilt the body leaves its tilt", a_round);
			Require(a_body.tiltsItself, "the body tilts by itself when the foot IK does not tilt it", a_round);
		}
	}
}

int main()
{
	for (int round = 1; round <= kRounds; ++round) {
		const float pitch = PickTilt(3.2f);
		const float limited = FootTilt::Limit(pitch);
		if (std::abs(pitch) <= FootTilt::kSteepest) {
			Require(limited == pitch, "a tilt within the limit stays as it is", round);
		} else {
			Require(limited == std::copysign(FootTilt::kSteepest, pitch), "a steeper tilt stops at the limit", round);
		}

		// The game may run the foot IK of a frame before or after the frame is reported. A body
		// that another version of the plugin or a save left stiff has to recover too.
		FootTilt tilt;
		Body body{ static_cast<std::uint8_t>(Pick(0, 1)), PickTilt(FootTilt::kSteepest) };
		const bool footIkFirst = Pick(0, 1) != 0;
		int away = 1;  // frames since the foot IK tilted the body
		for (int stretch = Pick(1, 8); stretch > 0; --stretch) {
			const auto footIk = static_cast<FootIk>(Pick(0, 3));
			const auto held = Pick(0, 2) == 0 ? std::optional{ PickTilt(FootTilt::kSteepest) } : std::nullopt;
			for (int frame = Pick(1, 12); frame > 0; --frame) {
				if (footIkFirst) {
					Place(tilt, body, footIk, held, round);
					away = footIk == FootIk::kTilts ? 0 : away;
				}
				const Body before = body;
				tilt.Frame(body.tiltsItself, body.pitch, held);
				if (away < 1) {
					Require(body.tiltsItself == before.tiltsItself && body.pitch == before.pitch, "the foot IK keeps the tilt while it runs", round);
				} else {
					Require(body.tiltsItself == (held ? 0 : 1), "the body tilts by itself again after the foot IK, unless a tilt is held", round);
					Require(body.pitch == held.value_or(before.pitch), "a tilt can be held out of sight", round);
				}
				++away;
				if (!footIkFirst) {
					Place(tilt, body, footIk, held, round);
					away = footIk == FootIk::kTilts ? 0 : away;
				}
			}
		}
	}

	std::puts("PASS");
	return 0;
}
