#pragma once

// Tells when someone who walks gets nowhere. Free of CommonLibSSE so it can be tested alone.
class StallWatch
{
public:
	struct Place
	{
		float x;
		float y;
		float z;
	};

	// Doro runs this far in a tenth of a second. Leaning against a rock she wriggles, but less.
	static constexpr float kProgress = 24.0f;

	// The longest that she stayed within kProgress of a place without being blocked, right
	// after she turned to a player who kept changing direction, was 0.41 seconds.
	static constexpr double kPatience = 0.6;

	// In that time Doro runs six times as far at her usual 243 units per second. Slowed down
	// by a spell she may walk on and still need longer for kProgress, so she is not blocked
	// before she could have run these six.
	static constexpr double kUnhindered = 6.0 * kProgress;

	// Whoever was told may have a reason to leave her there, such as a player who stands on a
	// ledge that no way leads up to. As long as she stays, telling them again is not urgent.
	static constexpr double kReminder = 3.0;

	// Without a step for this long, she was not walking in between.
	static constexpr double kLongestStep = 0.25;

	// To be called for every step, with the seconds of game time and the speed in units per
	// second that she is able to run at now. Returns true when the walk has made no progress
	// for kPatience and kUnhindered, and then every kReminder until it does.
	bool Step(double a_now, const Place& a_place, bool a_walking, float a_speed)
	{
		const double step = a_now - _last;
		const bool goesOn = _walking && a_walking && step <= kLongestStep;
		_walking = a_walking;
		_last = a_now;
		if (!goesOn || HasLeft(a_place)) {
			_from = a_place;
			_due = a_now + kPatience;
			_unhindered = 0.0;
			return false;
		}
		_unhindered += a_speed * step;
		if (a_now < _due || _unhindered < kUnhindered) {
			return false;
		}
		_due = a_now + kReminder;
		return true;
	}

private:
	bool HasLeft(const Place& a_place) const
	{
		const float x = a_place.x - _from.x;
		const float y = a_place.y - _from.y;
		const float z = a_place.z - _from.z;
		return x * x + y * y + z * z > kProgress * kProgress;
	}

	Place _from{};
	double _due = 0.0;
	double _unhindered = 0.0;  // how far she could have run since she was at _from
	double _last = 0.0;
	bool _walking = false;
};
