#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <optional>
#include <span>

// Reads the running game's machine code, so that member offsets do not depend on a table
// of game versions. Free of CommonLibSSE so it can be tested alone.
namespace GameCode
{
	using Code = std::span<const std::uint8_t>;

	// Whether every given instruction is somewhere in the code.
	inline bool ContainsAll(Code a_code, std::span<const Code> a_instructions)
	{
		return std::ranges::all_of(a_instructions, [&](Code a_instruction) {
			return !std::ranges::search(a_code, a_instruction).empty();
		});
	}

	// Where the `call rel32` that starts the code goes. Empty when the code starts with
	// anything else.
	inline std::optional<std::uintptr_t> ReadCallTarget(std::uintptr_t a_address, Code a_code)
	{
		constexpr std::size_t kLength = 5;  // opcode, rel32
		if (a_code.size() < kLength || a_code[0] != 0xE8) {
			return std::nullopt;
		}

		std::int32_t distance;
		std::memcpy(&distance, &a_code[1], sizeof(distance));
		return a_address + kLength + static_cast<std::uintptr_t>(static_cast<std::intptr_t>(distance));
	}

	// Whether a virtual function table entry can be replaced: it is the expected function of
	// the game, or it is outside the game's code, where another mod has put its own. Any other
	// function of the game means that the table is laid out differently.
	inline bool IsReplaceable(std::uintptr_t a_entry, std::uintptr_t a_expected, std::uintptr_t a_gameCode, std::size_t a_gameCodeSize)
	{
		const bool inGame = a_entry - a_gameCode < a_gameCodeSize;  // wraps around to a large distance before the code
		return a_entry == a_expected || !inGame;
	}

	// The displacement of the only `lea r64, [rcx + disp32]` in the code. Empty when
	// there is none, or more than one and the right one is unknown.
	inline std::optional<std::uint32_t> ReadFirstArgumentLea(Code a_code)
	{
		constexpr std::size_t kLength = 7;  // REX.W, opcode, ModRM, disp32

		std::optional<std::uint32_t> result;
		for (std::size_t i = 0; i + kLength <= a_code.size(); ++i) {
			const bool rexW = a_code[i] == 0x48 || a_code[i] == 0x4C;
			const bool lea = a_code[i + 1] == 0x8D;
			const bool rcxDisp32 = (a_code[i + 2] & 0b11'000'111) == 0b10'000'001;
			if (!rexW || !lea || !rcxDisp32) {
				continue;
			}
			if (result) {
				return std::nullopt;
			}

			std::uint32_t displacement;
			std::memcpy(&displacement, &a_code[i + 3], sizeof(displacement));
			result = displacement;
		}
		return result;
	}

	// The offset of the lock that every given function takes from its first argument.
	// Empty unless all of them can be read and agree.
	inline std::optional<std::uint32_t> ReadLockOffset(std::span<const Code> a_functions)
	{
		std::optional<std::uint32_t> result;
		for (const auto& function : a_functions) {
			const auto offset = ReadFirstArgumentLea(function);
			if (!offset || (result && *result != *offset)) {
				return std::nullopt;
			}
			result = offset;
		}
		return result;
	}
}
