// Properties of skse/DoroCollision/src/GameCode.h, checked on generated machine code.
// Built and run by check_doro_game_code.py with address and undefined-behaviour checks on.
#include "../../../skse/DoroCollision/src/GameCode.h"

#include <cstdio>
#include <cstdlib>
#include <random>
#include <vector>

namespace
{
	using Bytes = std::vector<std::uint8_t>;

	std::mt19937 rng{ 20261223 };

	std::uint32_t Pick(std::uint32_t a_below)
	{
		return std::uniform_int_distribution<std::uint32_t>{ 0, a_below - 1 }(rng);
	}

	void Require(bool a_condition, const char* a_what, int a_round)
	{
		if (!a_condition) {
			std::fprintf(stderr, "FAIL (round %d): %s\n", a_round, a_what);
			std::exit(1);
		}
	}

	// Anything without 8D, so that filler never forms a lea.
	void AppendFiller(Bytes& a_out, std::uint32_t a_count)
	{
		while (a_count-- > 0) {
			const auto byte = static_cast<std::uint8_t>(Pick(256));
			a_out.push_back(byte == 0x8D ? std::uint8_t{ 0x90 } : byte);
		}
	}

	void AppendLea(Bytes& a_out, std::uint8_t a_modRM, std::uint32_t a_displacement)
	{
		a_out.push_back(Pick(2) ? 0x48 : 0x4C);
		a_out.push_back(0x8D);
		a_out.push_back(a_modRM);
		for (int shift = 0; shift < 32; shift += 8) {
			a_out.push_back(static_cast<std::uint8_t>(a_displacement >> shift));
		}
	}

	// lea <random register>, [rcx + disp32]
	void AppendLockLea(Bytes& a_out, std::uint32_t a_displacement)
	{
		AppendLea(a_out, static_cast<std::uint8_t>(0x81 | (Pick(8) << 3)), a_displacement);
	}

	Bytes MakeFunction(std::uint32_t a_displacement)
	{
		Bytes code;
		AppendFiller(code, Pick(0x30));
		AppendLockLea(code, a_displacement);
		AppendFiller(code, Pick(0x20));
		return code;
	}

	Bytes MakeBytes(std::uint32_t a_count)
	{
		Bytes bytes(a_count);
		for (auto& byte : bytes) {
			byte = static_cast<std::uint8_t>(Pick(256));
		}
		return bytes;
	}

	bool ContainsAll(const Bytes& a_code, const std::vector<Bytes>& a_instructions)
	{
		const std::vector<GameCode::Code> views(a_instructions.begin(), a_instructions.end());
		return GameCode::ContainsAll(a_code, views);
	}

	std::optional<std::uint32_t> Read(const std::vector<Bytes>& a_functions)
	{
		const std::vector<GameCode::Code> views(a_functions.begin(), a_functions.end());
		return GameCode::ReadLockOffset(views);
	}
}

int main()
{
	Require(!Read({}), "no function gives no offset", 0);
	Require(!Read({ Bytes{} }), "empty code gives no offset", 0);
	Require(!ContainsAll({}, { Bytes{ 0x90 } }), "empty code contains no instruction", 0);

	for (int round = 1; round <= 20000; ++round) {
		// Multiples of 8, like every lock offset. None of their bytes is 8D.
		const std::uint32_t offset = Pick(0x100) * 8;
		const std::uint32_t other = offset + 8;

		std::vector<Bytes> functions;
		for (std::uint32_t count = 1 + Pick(5); count > 0; --count) {
			functions.push_back(MakeFunction(offset));
		}
		Require(Read(functions) == offset, "agreeing functions give their offset", round);

		const auto victim = Pick(static_cast<std::uint32_t>(functions.size()));

		auto changed = functions;
		changed.push_back(MakeFunction(other));
		std::swap(changed.back(), changed[victim]);
		Require(!Read(changed), "one function that disagrees gives no offset", round);

		changed = functions;
		changed[victim].clear();
		AppendFiller(changed[victim], 0x40);
		Require(!Read(changed), "one function without the instruction gives no offset", round);

		changed = functions;
		AppendLockLea(changed[victim], Pick(2) ? offset : other);
		Require(!Read(changed), "two candidates in one function give no offset", round);

		// Cut inside the instruction: must neither match nor read past the end.
		changed = functions;
		changed[victim].clear();
		AppendFiller(changed[victim], Pick(0x30));
		AppendLockLea(changed[victim], offset);
		changed[victim].resize(changed[victim].size() - 1 - Pick(6));
		changed[victim].shrink_to_fit();
		Require(!Read(changed), "a truncated instruction gives no offset", round);

		// Same opcode, but not [rcx + disp32].
		std::uint8_t modRM;
		do {
			modRM = static_cast<std::uint8_t>(Pick(256));
		} while ((modRM & 0b11'000'111) == 0b10'000'001 || modRM == 0x8D);
		changed = functions;
		changed[victim].clear();
		AppendLea(changed[victim], modRM, offset);
		Require(!Read(changed), "a lea from another address gives no offset", round);

		// A call from anywhere to anywhere within reach, forwards and backwards.
		const std::uintptr_t caller = 0x140000000 + Pick(0x4000000);
		const std::uintptr_t callee = 0x140000000 + Pick(0x4000000);
		const auto distance = static_cast<std::uint32_t>(callee - caller - 5);
		Bytes call{ 0xE8 };
		for (int shift = 0; shift < 32; shift += 8) {
			call.push_back(static_cast<std::uint8_t>(distance >> shift));
		}
		Require(GameCode::ReadCallTarget(caller, call) == callee, "a call gives the function it calls", round);
		auto notCall = call;
		notCall[0] ^= static_cast<std::uint8_t>(1 + Pick(255));
		Require(!GameCode::ReadCallTarget(caller, notCall), "another instruction gives no function", round);
		call.pop_back();
		call.shrink_to_fit();
		Require(!GameCode::ReadCallTarget(caller, call), "a truncated call gives no function", round);

		// A table entry: the expected function, another function of the game, or a function of
		// another module on either side of the game's code.
		const std::uintptr_t gameCode = 0x7FF600000000 + Pick(0x1000) * 0x10000ull;
		const std::uint32_t gameCodeSize = 0x100 + Pick(0x2000000);
		const std::uintptr_t expected = gameCode + Pick(gameCodeSize);
		const auto replaceable = [&](std::uintptr_t a_entry) {
			return GameCode::IsReplaceable(a_entry, expected, gameCode, gameCodeSize);
		};
		Require(replaceable(expected), "the expected function can be replaced", round);
		const std::uintptr_t neighbour = gameCode + Pick(gameCodeSize);
		Require(replaceable(neighbour) == (neighbour == expected), "another function of the game cannot be replaced", round);
		Require(replaceable(gameCode) == (gameCode == expected), "the first byte of the game's code belongs to the game", round);
		const std::uintptr_t last = gameCode + gameCodeSize - 1;
		Require(replaceable(last) == (last == expected), "the last byte of the game's code belongs to the game", round);
		Require(replaceable(last + 1) && replaceable(last + 1 + Pick(0x10000000)), "a function after the game's code can be replaced", round);
		Require(replaceable(gameCode - 1) && replaceable(gameCode - 1 - Pick(0x10000000)), "a function before the game's code can be replaced", round);

		// Long enough that random filler does not form an instruction by chance.
		std::vector<Bytes> instructions;
		Bytes code;
		for (std::uint32_t count = 1 + Pick(4); count > 0; --count) {
			instructions.push_back(MakeBytes(8 + Pick(4)));
			const auto filler = MakeBytes(Pick(0x20));
			code.insert(code.end(), filler.begin(), filler.end());
			code.insert(code.end(), instructions.back().begin(), instructions.back().end());
		}
		std::swap(instructions.front(), instructions[Pick(static_cast<std::uint32_t>(instructions.size()))]);
		Require(ContainsAll(code, instructions), "instructions are found in any order", round);

		auto cut = code;
		cut.pop_back();
		Require(!ContainsAll(cut, instructions), "a truncated instruction is not found", round);

		auto& missing = instructions[Pick(static_cast<std::uint32_t>(instructions.size()))];
		missing[Pick(static_cast<std::uint32_t>(missing.size()))] ^= static_cast<std::uint8_t>(1 + Pick(255));
		Require(!ContainsAll(code, instructions), "one instruction that differs is not found", round);
	}

	std::puts("PASS");
	return 0;
}
