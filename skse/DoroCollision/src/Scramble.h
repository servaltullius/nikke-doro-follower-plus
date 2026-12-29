#pragma once

#include <algorithm>
#include <cmath>
#include <optional>

#include "FootTilt.h"
#include "StallWatch.h"

// Has Doro try another posture when she pushes on and stays where she is. Free of CommonLibSSE
// so it can be tested alone.
//
// No single tilt gets her everywhere. With her nose up she is wedged into a crack that she
// walks out of when she is level, and level she stands before a ledge that she climbs with her
// nose up. So she tries the other one, then her first one again, before a way around has to be
// found.
class Scramble
{
public:
	using Place = StallWatch::Place;

	// How far the pushing would have brought her before it counts as getting nowhere. As a
	// distance, it holds for every speed. It adds up as a vector, so turning around on the
	// spot does not count.
	static constexpr float kNotice = 3.0f * StallWatch::kProgress;

	// The same for giving up a posture. Where one helped in the game, it did so within 70 units
	// of pushing.
	static constexpr float kPatience = 4.0f * StallWatch::kProgress;

	// The other posture and back. Further changes hardly ever helped in the game. They only
	// showed a Doro who reared up again and again.
	static constexpr int kTries = 2;

	// Radians per second. A tenth of a second from level to the steepest tilt.
	static constexpr float kTurnRate = 8.0f;

	// To be called once per frame. a_pushX and a_pushY are how far she would get in this frame
	// if nothing were in her way, both 0 while she does not walk. a_pitch is her tilt now,
	// negative with the nose up. Without a_mayRear she lies level when she was tilted, and
	// tries nothing else. Returns the tilt to hold in this frame, or nothing while she is to
	// tilt as usual.
	std::optional<float> Step(
		float        a_seconds,
		const Place& a_place,
		float        a_pushX,
		float        a_pushY,
		float        a_pitch,
		bool         a_mayRear)
	{
		if ((a_pushX == 0.0f && a_pushY == 0.0f) || HasLeft(a_place)) {
			_from = a_place;
			_tries = 0;
			Push(0.0f, 0.0f);
			return std::nullopt;
		}

		Push(_pushX + a_pushX, _pushY + a_pushY);
		if (std::hypot(_pushX, _pushY) >= (_tries == 0 ? kNotice : kPatience)) {
			Push(0.0f, 0.0f);
			if (_tries == 0) {
				_pitch = a_pitch;
				_target = a_pitch;
			}
			if (std::abs(_target) > 0.5f * FootTilt::kSteepest) {
				_target = 0.0f;
				++_tries;
			} else if (a_mayRear) {
				_target = -FootTilt::kSteepest;
				++_tries;
			} else if (_tries > 0) {
				_tries = kTries + 1;
			}
		}
		if (_tries == 0 || _tries > kTries) {
			return std::nullopt;
		}
		const float turn = kTurnRate * a_seconds;
		_pitch += std::clamp(_target - _pitch, -turn, turn);
		return _pitch;
	}

private:
	bool HasLeft(const Place& a_place) const
	{
		return std::hypot(a_place.x - _from.x, a_place.y - _from.y, a_place.z - _from.z) > StallWatch::kProgress;
	}

	void Push(float a_x, float a_y)
	{
		_pushX = a_x;
		_pushY = a_y;
	}

	Place _from{};
	float _pushX = 0.0f;  // since she was at _from, or since the last change
	float _pushY = 0.0f;
	float _pitch = 0.0f;
	float _target = 0.0f;
	int _tries = 0;
};
