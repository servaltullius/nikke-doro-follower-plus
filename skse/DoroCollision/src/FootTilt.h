#pragma once

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <numbers>
#include <optional>
#include <utility>

// Settles who tilts Doro's body while she climbs. Free of CommonLibSSE so it can be tested alone.
//
// Her body tilts by itself, up to 47 degrees. While she is drawn, the game's foot IK takes that
// over, without a limit, and has the body stop. Pushed to 60 or 70 degrees she catches on a
// ledge that she walks over at 47. Once she is out of sight the foot IK no longer runs, but the
// body was not told to go on. It keeps the tilt it had, level for example, and she stops at the
// first steep rock.
class FootTilt
{
public:
	// The limit that the body keeps by itself, in radians.
	static constexpr float kSteepest = 47.0f * std::numbers::pi_v<float> / 180.0f;

	static constexpr float Limit(float a_pitch)
	{
		return std::clamp(a_pitch, -kSteepest, kSteepest);
	}

	// Runs the foot IK and settles the tilt that it leaves. a_tiltsItself is whether the body
	// works out its own tilt, and a_held the tilt to have in this frame, if any.
	//
	// The foot IK does not tilt the body every time. It may hand it back, or return before it
	// has touched anything, and the tilt of an earlier frame would stay. So the body tilts by
	// itself unless the foot IK takes over in this very call.
	template <class FootIk>
	bool Place(std::uint8_t& a_tiltsItself, float& a_pitch, std::optional<float> a_held, FootIk&& a_footIk)
	{
		a_tiltsItself = 1;
		const bool placed = std::forward<FootIk>(a_footIk)();
		if (a_tiltsItself == 0) {
			_frames.store(0, std::memory_order_relaxed);
		}
		if (a_held) {
			a_tiltsItself = 0;
		}
		a_pitch = a_held.value_or(Limit(a_pitch));
		return placed;
	}

	// To be called once per frame, before or after the foot IK of that frame. Once the foot IK
	// has not tilted the body for a whole frame, the body has to tilt by itself again.
	void Frame(std::uint8_t& a_tiltsItself, float& a_pitch, std::optional<float> a_held)
	{
		if (_frames.fetch_add(1, std::memory_order_relaxed) >= 1) {
			a_tiltsItself = a_held ? 0 : 1;
			a_pitch = a_held.value_or(a_pitch);
		}
	}

private:
	std::atomic<std::uint64_t> _frames = 1;  // since the foot IK tilted the body; it has not yet
};
