#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <exception>
#include <filesystem>
#include <limits>
#include <mutex>
#include <numbers>
#include <optional>
#include <string_view>

#include <RE/Skyrim.h>
#include <SKSE/Logger.h>
#include <SKSE/SKSE.h>

#include <spdlog/sinks/basic_file_sink.h>
#include <spdlog/spdlog.h>

#include "FootTilt.h"
#include "GameCode.h"
#include "Scramble.h"
#include "StallWatch.h"

using namespace std::literals;

SKSEPluginInfo(
	.Version = REL::Version{ 1, 3, 6, 0 },
	.Name = "DoroCollision"sv,
	.Author = ""sv,
	.SupportEmail = ""sv,
	.StructCompatibility = SKSE::StructCompatibility::Independent,
	.RuntimeCompatibility = SKSE::VersionIndependence::AddressLibrary,
	.MinimumSKSEVersion = REL::Version{ 2, 0, 0, 0 }
)

namespace
{
	constexpr RE::FormID kDoroLocalFormID = 0x000800;
	constexpr RE::FormID kPlacedDoroLocalFormID = 0x00081B;
	constexpr auto kDoroPluginName = "AE_StellarBlade_Doro.esp"sv;
	constexpr auto kNoCollisionFlag = static_cast<std::uint32_t>(RE::CFilter::Flag::kNoCollision);

	RE::TESNPC* g_doroBase = nullptr;
	std::atomic_bool g_loggedFirstPassage = false;

	// The Doro that the player last came across. The next game may give its handle to another
	// actor, so whoever reads it checks that it is Doro.
	std::atomic<RE::RefHandle> g_knownDoro = 0;

	// The script VM that SKSE handed over. CommonLibSSE looks for it at an offset that is wrong
	// on 1.7.104.
	RE::BSScript::IVirtualMachine* g_scripts = nullptr;

	// The plugin only sees what happens to Doro. DoroFollowerController decides what she does
	// about it. Runs on the main thread.
	void TellScripts(RE::Actor* a_doro, const RE::BSFixedString& a_event)
	{
		auto* policy = g_scripts ? g_scripts->GetObjectHandlePolicy() : nullptr;
		if (a_doro && policy) {
			const auto handle = policy->GetHandleForObject(static_cast<RE::VMTypeID>(RE::Actor::FORMTYPE), a_doro);
			RE::BSScript::ZeroFunctionArguments arguments;
			g_scripts->SendEvent(handle, a_event, &arguments);
		}
	}

	// The game tells no script but the player's that a save was loaded. Doro's timer lives in
	// the save, and version 1.1.2 switched it off whenever she was left behind.
	void TellScriptsGameLoaded()
	{
		auto* dataHandler = RE::TESDataHandler::GetSingleton();
		TellScripts(dataHandler ? dataHandler->LookupForm<RE::Actor>(kPlacedDoroLocalFormID, kDoroPluginName) : nullptr,
			"OnDoroGameLoaded");
	}

	// Where BSAnimationGraphManager keeps its update lock: 98 on 1.5.97, A0 on 1.6.1170
	// and 1.7.104. Waiting on any other address never ends, so it is read from the game
	// itself. Set once while the plugin loads; empty if the game code looks different.
	std::optional<std::uint32_t> g_updateLockOffset;

	bool IsDoro(const RE::Actor* a_actor)
	{
		return a_actor && g_doroBase && a_actor->GetActorBase() == g_doroBase;
	}

	void RememberDoro(RE::Actor* a_actor)
	{
		if (IsDoro(a_actor)) {
			g_knownDoro.store(a_actor->GetHandle().native_handle(), std::memory_order_relaxed);
		}
	}

	bool SetCharacterCollisionDisabled(RE::Actor* a_actor, bool a_disabled)
	{
		if (!a_actor) {
			return false;
		}

		auto* controller = a_actor->GetCharController();
		if (!controller) {
			return false;
		}

		using Flags = RE::CHARACTER_FLAGS;
		if (a_disabled) {
			controller->flags.set(Flags::kNotPushable, Flags::kNoCharacterCollisions);
			RememberDoro(a_actor);
		} else {
			controller->flags.reset(Flags::kNotPushable, Flags::kNoCharacterCollisions);
		}

		return true;
	}

	// Havok 2010.2 classes that CommonLibSSE leaves opaque. The offsets come from
	// their constructors and the foot placement solve, which are identical in
	// SkyrimSE 1.5.97, 1.6.1170 and 1.7.104.
	struct FootPlacementSolver
	{
		std::byte pad00[0x6C];
		float maxAnkleHeight;  // 6C - model space, already multiplied by the actor scale
	};
	static_assert(offsetof(FootPlacementSolver, maxAnkleHeight) == 0x6C);

	struct FootIkLeg
	{
		std::byte pad00[0x20];
		FootPlacementSolver* solver;  // 20
		std::byte pad28[0x8];
	};
	static_assert(sizeof(FootIkLeg) == 0x30);

	struct FootIkDriver
	{
		std::byte pad00[0x10];
		RE::hkArray<FootIkLeg> legs;  // 10
	};
	static_assert(offsetof(FootIkDriver, legs) == 0x10);

	bool HasVTable(const void* a_object, const REL::VariantID& a_vtable)
	{
		return a_object && *static_cast<const std::uintptr_t*>(a_object) == a_vtable.address();
	}

	std::optional<std::uint32_t> ReadUpdateLockOffset()
	{
		// Graph manager functions that start by locking their first argument.
		constexpr std::size_t kPrologueSize = 0x40;
		const auto prologue = [](REL::RelocationID a_id) {
			return GameCode::Code{ reinterpret_cast<const std::uint8_t*>(a_id.address()), kPrologueSize };
		};
		const std::array functions{
			prologue(RELOCATION_ID(62414, 63356)),
			prologue(RELOCATION_ID(62419, 63361)),
			prologue(RELOCATION_ID(62426, 63368)),
			prologue(RELOCATION_ID(62432, 63374))
		};
		return GameCode::ReadLockOffset(functions);
	}

	// The skeever's foot IK pulls every ankle down to a low maximum height, which
	// flattens Doro's raised hands and feet. Each actor has its own solvers, so
	// lifting the limit here leaves the other skeevers alone. Returns false until
	// the game has created the solvers for the current animation graph, and always
	// when the update lock could not be located.
	bool LiftFootIkHeightLimit(RE::Actor* a_actor)
	{
		RE::BSTSmartPointer<RE::BSAnimationGraphManager> manager;
		if (!g_updateLockOffset || !a_actor || !a_actor->GetAnimationGraphManager(manager) || !manager) {
			return false;
		}

		auto& updateLock = REL::RelocateMember<RE::BSSpinLock>(manager.get(), *g_updateLockOffset);
		bool lifted = false;
		RE::BSSpinLockGuard lock(updateLock);
		for (const auto& graph : manager->graphs) {
			auto* object = graph ? graph->characterInstance.footIkDriver.get() : nullptr;
			if (!HasVTable(object, RE::VTABLE_hkbFootIkDriver[0])) {
				continue;
			}

			for (auto& leg : reinterpret_cast<FootIkDriver*>(object)->legs) {
				if (HasVTable(leg.solver, RE::VTABLE_hkaFootPlacementIkSolver[0])) {
					leg.solver->maxAnkleHeight = std::numeric_limits<float>::max();
					lifted = true;
				}
			}
		}

		return lifted;
	}

	RE::Actor* FindActor(const RE::hkpRigidBody* a_body)
	{
		auto* ref = a_body ? RE::TESHavokUtilities::FindCollidableRef(a_body->collidable) : nullptr;
		return ref && ref->Is(RE::FormType::ActorCharacter) ? static_cast<RE::Actor*>(ref) : nullptr;
	}

	// The Havok body that a character controller moves, or nullptr for one that has none, such
	// as the player's. CommonLibSSE does not name this virtual function.
	constexpr std::size_t kGetRigidBodyIndex = 0x10;

	RE::hkpRigidBody* GetRigidBody(const RE::bhkCharacterController* a_controller)
	{
		using Function = RE::hkpRigidBody* (*)(const RE::bhkCharacterController*);
		const auto* vtable = *reinterpret_cast<const Function* const*>(a_controller);
		return vtable[kGetRigidBodyIndex](a_controller);
	}

	// Whether this address, which the running game calls, is the function that this plugin was
	// written for. Another mod may have put its own there first, as Open Animation Replacer does.
	bool IsReplaceable(std::uintptr_t a_function, REL::RelocationID a_expected)
	{
		const auto game = REL::Module::get().segment(REL::Segment::textx);
		return GameCode::IsReplaceable(a_function, a_expected.address(), game.address(), game.size());
	}

	bool IsReplaceable(const REL::Relocation<std::uintptr_t>& a_vtable, std::size_t a_index, REL::RelocationID a_expected)
	{
		return IsReplaceable(reinterpret_cast<const std::uintptr_t*>(a_vtable.address())[a_index], a_expected);
	}

	std::optional<std::uintptr_t> ReadCallTarget(std::uintptr_t a_call)
	{
		constexpr std::size_t kCallSize = 5;
		return GameCode::ReadCallTarget(a_call, { reinterpret_cast<const std::uint8_t*>(a_call), kCallSize });
	}

	// Doro does not collide while the game moves the player, so the player walks and attacks
	// through her. For the rest of the frame she collides as usual, or she would fall through
	// the floor.
	//
	// The game names the character that the player bumped into only after a move that was
	// blocked, and forgets it after one that was not. Going by that alone, two moves out of
	// three are lost: one is blocked, and in the next the game drops the motion of the
	// animation because the contact is still there. So Doro is remembered once she is known.
	struct PlayerMovementHook
	{
		static void Thunk(RE::Actor* a_actor, float a_delta)
		{
			const auto* controller = a_actor && a_actor->IsPlayerRef() ? a_actor->GetCharController() : nullptr;
			if (!controller) {
				Original(a_actor, a_delta);
				return;
			}

			if (const auto bumped = controller->bumpedCharCollisionObject) {
				RememberDoro(FindActor(bumped.get()));
			}

			// Keeps the Havok object alive while the original movement call runs.
			const auto body = FindDoroNear(a_actor);
			if (!body) {
				Original(a_actor, a_delta);
				return;
			}

			auto& filterInfo = body->collidable.broadPhaseHandle.collisionFilterInfo;
			const bool wasAlreadyDisabled = (filterInfo & kNoCollisionFlag) != 0;
			filterInfo |= kNoCollisionFlag;

			Original(a_actor, a_delta);

			if (!wasAlreadyDisabled) {
				filterInfo &= ~kNoCollisionFlag;
			}

			if (!g_loggedFirstPassage.exchange(true)) {
				SKSE::log::info("DoroCollision: the player moves through Doro.");
			}
		}

		// Returns false without touching the game when the call to replace is not there, or when
		// either kind of character controller has another function where GetRigidBody was.
		static bool Install()
		{
			const REL::Relocation<std::uintptr_t> update{ RELOCATION_ID(36359, 37350) };
			const auto call = update.address() + REL::VariantOffset{ 0xF0, 0xFB, 0x0 }.offset();
			const auto move = ReadCallTarget(call);
			const REL::Relocation<std::uintptr_t> proxy{ RE::VTABLE_bhkCharProxyController[1] };
			const REL::Relocation<std::uintptr_t> rigidBody{ RE::VTABLE_bhkCharRigidBodyController[0] };
			if (!move || !IsReplaceable(*move, RELOCATION_ID(36365, 37356)) ||
				!IsReplaceable(proxy, kGetRigidBodyIndex, RELOCATION_ID(77251, 79137)) ||
				!IsReplaceable(rigidBody, kGetRigidBodyIndex, RELOCATION_ID(77309, 79189))) {
				return false;
			}

			Original = SKSE::GetTrampoline().write_call<5>(call, Thunk);
			return true;
		}

		static inline REL::Relocation<decltype(Thunk)> Original;

	private:
		static RE::hkRefPtr<RE::hkpRigidBody> FindDoroNear(const RE::Actor* a_player)
		{
			constexpr float kReach = 200.0f;  // farther than both bodies and one step at any speed
			const auto doro = RE::Actor::LookupByHandle(g_knownDoro.load(std::memory_order_relaxed));
			if (!IsDoro(doro.get()) || doro->GetPosition().GetDistance(a_player->GetPosition()) > kReach) {
				return nullptr;
			}

			const auto* controller = doro->GetCharController();
			return RE::hkRefPtr<RE::hkpRigidBody>(controller ? GetRigidBody(controller) : nullptr);
		}
	};

	// Keeps the game's foot IK from tilting Doro's body further than the body tilts by itself, and
	// has the body go on when the foot IK stops. FootTilt.h tells why. When she gets nowhere, she
	// tries another tilt, as Scramble.h tells. The feet are still placed on the ground, and other
	// actors keep the game's behaviour.
	struct FootIkHook
	{
		// Called once per frame, whether or not Doro is drawn, with the length of the frame.
		static void OnFrame(const RE::Actor* a_doro, float a_seconds)
		{
			auto* controller = _installed ? a_doro->GetCharController() : nullptr;
			if (!controller) {
				return;
			}

			const bool onGround = controller->context.currentState == RE::hkpCharacterStateType::kOnGround;
			const float reach = onGround ? RE::bhkWorld::GetWorldScaleInverse() * a_seconds : 0.0f;
			const auto& velocity = controller->outVelocity.quad;
			const auto place = a_doro->GetPosition();
			// Indoors she would rear at furniture and walls. In the game that got her nowhere.
			const auto* cell = a_doro->GetParentCell();
			const auto held = _scramble.Step(
				a_seconds,
				{ place.x, place.y, place.z },
				velocity[0] * reach,
				velocity[1] * reach,
				controller->pitchAngle,
				cell && !cell->IsInteriorCell());
			_held.store(held, std::memory_order_relaxed);
			_tilt.Frame(TiltsItself(*controller), controller->pitchAngle, held);
		}

		// Returns false without touching the game when its code is not the code that the offsets
		// were read from. Another mod may have replaced a call before. Its function is then called
		// in turn, and the game's own code is still there to be checked.
		static bool Install()
		{
			constexpr std::size_t kPlaceSize = 0x630;  // 5B0 on 1.5.97, longer on later versions
			static constexpr std::array<std::uint8_t, 6> kSettleTilt{ 0x88, 0x8E, 0x1F, 0x03, 0, 0 };              // mov [rsi+31F], cl
			static constexpr std::array<std::uint8_t, 8> kWritePitch{ 0xF3, 0x0F, 0x11, 0x86, 0x4C, 0x02, 0, 0 };  // movss [rsi+24C], xmm0
			constexpr std::array<GameCode::Code, 2> kPlaceCode{ kSettleTilt, kWritePitch };
			const REL::Relocation<std::uintptr_t> place{ RELOCATION_ID(42527, 43690) };
			if (!GameCode::ContainsAll({ reinterpret_cast<const std::uint8_t*>(place.address()), kPlaceSize }, kPlaceCode)) {
				return false;
			}

			// Every call hands over the actor in the same way.
			constexpr std::array<std::uint8_t, 6> kPassActor{
				0x75, 0x08,        // jne, over the call
				0x48, 0x8B, 0xCB,  // mov rcx, rbx
				0xE8               // call
			};
			struct Call
			{
				REL::RelocationID function;
				REL::VariantOffset offset;
				void (*replace)(std::uintptr_t a_call);
			};
			const std::array calls{
				Call{ RELOCATION_ID(39446, 40522), REL::VariantOffset{ 0x21, 0x21, 0x0 }, Replace<0> },
				Call{ RELOCATION_ID(40362, 41375), REL::VariantOffset{ 0x77, 0x77, 0x0 }, Replace<1> },
				Call{ RELOCATION_ID(0, 41447), REL::VariantOffset{ 0x0, 0x80, 0x0 }, Replace<2> }  // not in 1.5.97
			};
			const auto count = REL::Module::IsAE() ? calls.size() : calls.size() - 1;
			for (std::size_t index = 0; index < count; ++index) {
				const auto call = calls[index].function.address() + calls[index].offset.offset();
				const GameCode::Code callCode{ reinterpret_cast<const std::uint8_t*>(call + 1 - kPassActor.size()), kPassActor.size() };
				const auto placed = ReadCallTarget(call);
				if (!std::ranges::equal(callCode, kPassActor) || !placed || !IsReplaceable(*placed, RELOCATION_ID(42527, 43690))) {
					return false;
				}
			}
			for (std::size_t index = 0; index < count; ++index) {
				calls[index].replace(calls[index].function.address() + calls[index].offset.offset());
			}
			_installed = true;
			return true;
		}

	private:
		// Whether the body works out its own tilt. The foot IK clears it to do that instead.
		// Install looks for the instruction that this offset comes from.
		static std::uint8_t& TiltsItself(RE::bhkCharacterController& a_controller)
		{
			constexpr std::size_t kOffset = 0x31F;
			static_assert(kOffset < sizeof(RE::bhkCharacterController));
			return reinterpret_cast<std::uint8_t*>(&a_controller)[kOffset];
		}

		// Another mod may have replaced one of the calls, so each keeps its own function.
		template <std::size_t Index>
		static bool PlaceFeet(RE::Actor* a_actor)
		{
			auto* controller = IsDoro(a_actor) ? a_actor->GetCharController() : nullptr;
			if (!controller) {
				return _original<Index>(a_actor);
			}

			return _tilt.Place(
				TiltsItself(*controller),
				controller->pitchAngle,
				_held.load(std::memory_order_relaxed),
				[&]() { return _original<Index>(a_actor); });
		}

		template <std::size_t Index>
		static void Replace(std::uintptr_t a_call)
		{
			_original<Index> = SKSE::GetTrampoline().write_call<5>(a_call, PlaceFeet<Index>);
		}

		template <std::size_t Index>
		static inline REL::Relocation<bool(RE::Actor*)> _original;
		static inline bool _installed = false;  // set before any actor is animated
		static inline FootTilt _tilt;
		static inline Scramble _scramble;
		static inline std::atomic<std::optional<float>> _held;  // the tilt that _scramble asks for in this frame
	};

	// What a movement planner asks an actor to do until its next turn. CommonLibSSE does not
	// have it. MovementPlannerArbiter clears the weights and the speed before it asks.
	struct PlannedMovement
	{
		float moveWeight;        // 00
		RE::NiPoint3 direction;  // 04 - world angles, z is the heading to walk to
		float speed;             // 10 - 0 once the actor is close enough
		float turnWeight;        // 14
		RE::NiPoint3 facing;     // 18 - world angles, z is the heading to turn to
	};
	static_assert(offsetof(PlannedMovement, facing) == 0x18);

	// What KeepOffsetFromActor asks for, the way the planner keeps it.
	struct FollowRequest
	{
		RE::ActorHandle target;  // 00
		RE::NiPoint3 offset;     // 04
		RE::NiPoint3 angle;      // 10
		float catchUpRadius;     // 1C
		float followRadius;      // 20
	};
	static_assert(sizeof(FollowRequest) == 0x24);

	// Doro runs at half the speed of a skeever because it is half the size: 243 units per
	// second, where the player runs at 288 and sprints at up to 550. Whoever kept running left it
	// behind until the script placed it beside them again.
	//
	// The game hands an actor the speeds of its movement type scaled by its size and its
	// SpeedMult. Doro's are scaled once more, by how far away the actor it follows is. Beside
	// the player nothing changes, and it settles at the distance where it is as fast as the
	// player. SpeedMult itself stays as it is, so nothing of this gets into a save.
	struct CatchUpHook
	{
		// The start of BSAnimationUpdateData, which CommonLibSSE only declares.
		struct AnimationUpdate
		{
			float deltaTime;  // 00
		};

		static constexpr float kUsualSpeedDistance = 180.0f;  // farther than the follow radius, where it already runs
		static constexpr float kFullSpeedDistance = 480.0f;
		static constexpr float kFullSpeedScale = 2.6f;  // 630 units per second

		// In steps, so that the speeds are not stored again for every unit it moves.
		static constexpr float ScaleAt(float a_distance)
		{
			constexpr float kStepsPerScale = 20.0f;
			const float away = (a_distance - kUsualSpeedDistance) / (kFullSpeedDistance - kUsualSpeedDistance);
			const float scale = std::lerp(1.0f, kFullSpeedScale, std::clamp(away, 0.0f, 1.0f));
			return static_cast<float>(static_cast<int>(scale * kStepsPerScale + 0.5f)) / kStepsPerScale;
		}

		// Called whenever the planner makes Doro follow. The scale is only good for a moment:
		// once the planner stops, because Doro waits or was dismissed, it walks as usual.
		static void Follow(float a_distance)
		{
			_wanted.store(ScaleAt(a_distance), std::memory_order_relaxed);
			_until.store((Clock::now() + kValidFor).time_since_epoch().count(), std::memory_order_relaxed);
		}

		static bool GetSpeeds(RE::Actor* a_actor, const RE::BSFixedString& a_name, RE::Movement::TypeData& a_type)
		{
			const bool found = _originalGetSpeeds(a_actor, a_name, a_type);
			if (found && IsDoro(a_actor)) {
				const float scale = _applied.load(std::memory_order_relaxed);
				for (std::uint32_t direction = 0; direction < RE::Movement::SPEED_DIRECTIONS::kRotations; ++direction) {
					for (float& speed : a_type.defaultData.speeds[direction]) {
						speed *= scale;
					}
				}
				using Directions = RE::Movement::SPEED_DIRECTIONS;
				_runSpeed.store(a_type.defaultData.speeds[Directions::kForward][RE::Movement::MaxSpeeds::kRun], std::memory_order_relaxed);
			}
			return found;
		}

		// The run has one animation, made for the usual speed. Its time passes as much faster
		// as the body moves, or the feet would slide. The game asks every actor to adjust the
		// step that its animations are about to take, so this also runs once per frame.
		static void ModifyAnimationUpdate(RE::Character* a_actor, AnimationUpdate& a_update)
		{
			_originalModifyAnimationUpdate(a_actor, a_update);
			if (IsDoro(a_actor)) {
				FootIkHook::OnFrame(a_actor, a_update.deltaTime);
				_seconds.store(Seconds() + a_update.deltaTime, std::memory_order_relaxed);
				const float applied = _applied.load(std::memory_order_relaxed);
				a_update.deltaTime *= applied;
				if (WantedScale() != applied && !_applying.exchange(true)) {
					SKSE::GetTaskInterface()->AddTask([handle = a_actor->GetHandle()] { Apply(handle); });
				}
			}
		}

		// How long Doro has been animated. Passes slower while the game runs in slow motion, and
		// not at all while it is paused.
		static double Seconds()
		{
			return _seconds.load(std::memory_order_relaxed);
		}

		// How fast Doro runs with the speeds that the game gave her last, in units per second.
		static float RunSpeed()
		{
			return _runSpeed.load(std::memory_order_relaxed);
		}

		// Returns false without touching the game when what it replaces is not there.
		static bool Install()
		{
			const REL::Relocation<std::uintptr_t> getSpeeds{ RELOCATION_ID(36918, 37943) };
			const REL::Relocation<std::uintptr_t> getMovementType{ RELOCATION_ID(36919, 37944) };
			const REL::Relocation<std::uintptr_t> storeSpeeds{ RELOCATION_ID(36916, 37941) };
			const auto speedsCall = getMovementType.address() + REL::VariantOffset{ 0xA1, 0x146, 0x0 }.offset();
			const auto typeCall = storeSpeeds.address() + REL::VariantOffset{ 0xA2, 0x93, 0x0 }.offset();
			REL::Relocation<std::uintptr_t> vtable{ RE::VTABLE_Character[0] };
			constexpr std::size_t kModifyAnimationUpdateIndex = 0x79;
			if (ReadCallTarget(speedsCall) != getSpeeds.address() || ReadCallTarget(typeCall) != getMovementType.address() ||
				!IsReplaceable(vtable, kModifyAnimationUpdateIndex, RELOCATION_ID(37026, 38054))) {
				return false;
			}

			_storeSpeeds = storeSpeeds.address();
			_originalModifyAnimationUpdate = vtable.write_vfunc(kModifyAnimationUpdateIndex, ModifyAnimationUpdate);
			_originalGetSpeeds = SKSE::GetTrampoline().write_call<5>(speedsCall, GetSpeeds);
			return true;
		}

	private:
		using Clock = std::chrono::steady_clock;
		static constexpr auto kValidFor = std::chrono::milliseconds(250);

		static float WantedScale()
		{
			const bool valid = Clock::now().time_since_epoch().count() < _until.load(std::memory_order_relaxed);
			return valid ? _wanted.load(std::memory_order_relaxed) : 1.0f;
		}

		// An actor keeps the speeds it was given until its movement type or its SpeedMult
		// changes. This makes the game give them again, the way it does after a SpeedMult
		// change. Runs on the main thread.
		static void Apply(const RE::ActorHandle& a_handle)
		{
			_applying.store(false);
			if (const auto actor = a_handle.get()) {
				_applied.store(WantedScale(), std::memory_order_relaxed);
				_storeSpeeds(actor.get());
			}
		}

		static inline REL::Relocation<decltype(GetSpeeds)> _originalGetSpeeds;
		static inline REL::Relocation<decltype(ModifyAnimationUpdate)> _originalModifyAnimationUpdate;
		static inline REL::Relocation<void(RE::Actor*)> _storeSpeeds;
		static inline std::atomic<float> _wanted = 1.0f;
		static inline std::atomic<Clock::rep> _until = 0;
		static inline std::atomic<float> _applied = 1.0f;  // to the speeds that Doro has now
		static inline std::atomic_bool _applying = false;
		static inline std::atomic<double> _seconds = 0.0;
		static inline std::atomic<float> _runSpeed = 243.0f;  // as usual, until the game gives her another
	};
	static_assert(CatchUpHook::ScaleAt(120.0f) == 1.0f);                                             // FollowCatchUpRadius in DoroFollowerController
	static_assert(243.0f * CatchUpHook::ScaleAt(CatchUpHook::kFullSpeedDistance) > 550.0f);  // the fastest player sprint measured

	// The game tells an actor's animation graph which way the actor walks only when that
	// changes. A graph that is coming to a stop refuses, and the game does not tell it again.
	// When Doro steps back, stops and starts within a moment, the graph still walks backward,
	// and Doro runs after the player with that animation. So the graph hears the direction
	// at every start. It refuses the event when it already walks that way.
	struct MoveStartHook
	{
		static bool NotifyAnimationGraph(RE::IAnimationGraphManagerHolder* a_holder, const RE::BSFixedString& a_event)
		{
			static const RE::BSFixedString moveStart{ "moveStart" };
			static const RE::BSFixedString moveForward{ "moveForward" };
			static const RE::BSFixedString moveBackward{ "moveBackward" };
			static const RE::BSFixedString walksBackward{ "iSyncForwardState" };  // 0 forward, 1 backward

			const bool accepted = _original(a_holder, a_event);
			if (accepted && a_event == moveStart && IsDoro(static_cast<RE::Actor*>(a_holder))) {
				if (std::int32_t backward = 0; a_holder->GetGraphVariableInt(walksBackward, backward)) {
					_original(a_holder, backward ? moveBackward : moveForward);
				}
			}
			return accepted;
		}

		// Returns false without touching the game when what it replaces is not there.
		static bool Install()
		{
			REL::Relocation<std::uintptr_t> vtable{ RE::VTABLE_Character[3] };  // IAnimationGraphManagerHolder
			constexpr std::size_t kNotifyAnimationGraphIndex = 0x1;
			if (!IsReplaceable(vtable, kNotifyAnimationGraphIndex, RELOCATION_ID(37020, 38048))) {
				return false;
			}

			_original = vtable.write_vfunc(kNotifyAnimationGraphIndex, NotifyAnimationGraph);
			return true;
		}

	private:
		static inline REL::Relocation<decltype(NotifyAnimationGraph)> _original;
	};

	// Two faults of the game's KeepOffsetFromActor leave a follower behind. Both are
	// corrected for Doro alone; other actors keep the game's behaviour.
	//
	// It plans a heading of "the way the actor already faces, plus the angle that the script
	// gave", so the actor never turns to the one it follows. A skeever cannot walk sideways
	// and barely backs up: it stands still while the player is beside it and crawls while the
	// player is behind it. Doro faces the way it walks instead, and the game turns it with the
	// usual speed and animations.
	//
	// It also drops a request that arrives while the actor plays an animation that moves it,
	// such as a skeever's idle: the planner is detached until that animation ends, and comes
	// back with the request before. For Doro that is usually the one that made it wait, so it
	// keeps standing there. The request is kept here and handed to the planner the next time
	// it plans. If the planner did get it, that writes the same values again.
	struct KeepOffsetHook
	{
		// The movement planner part of MovementPlannerAgentKeepOffset.
		struct Planner
		{
			std::byte pad00[0x20];
			FollowRequest request;  // 20

			RE::IMovementState* Owner() const
			{
				return *reinterpret_cast<RE::IMovementState* const*>(reinterpret_cast<const std::byte*>(this) - 0x8);
			}
		};
		static_assert(offsetof(Planner, request) == 0x20);

		static void KeepOffset(RE::Actor* a_actor, const RE::ActorHandle& a_target, const RE::NiPoint3& a_offset,
			const RE::NiPoint3& a_angle, float a_catchUpRadius, float a_followRadius)
		{
			if (IsDoro(a_actor)) {
				const std::scoped_lock lock(_undeliveredLock);
				_undelivered = FollowRequest{ a_target, a_offset, a_angle, a_catchUpRadius, a_followRadius };
			}
			_originalKeepOffset(a_actor, a_target, a_offset, a_angle, a_catchUpRadius, a_followRadius);
		}

		static void Plan(Planner* a_planner, const void* a_step, PlannedMovement* a_plan)
		{
			auto* actor = skyrim_cast<RE::Actor*>(a_planner->Owner());
			const bool isDoro = IsDoro(actor);
			if (isDoro) {
				const std::scoped_lock lock(_undeliveredLock);
				if (_undelivered) {
					a_planner->request = *_undelivered;
					_undelivered.reset();
				}
			}

			_originalPlan(a_planner, a_step, a_plan);

			if (isDoro) {
				const auto target = a_planner->request.target.get();
				const bool walks = target && a_plan->speed > 0.0f;
				const auto away = walks ? target->GetPosition() - actor->GetPosition() : RE::NiPoint3{};
				if (walks) {
					a_plan->facing.z = a_plan->direction.z;
					CatchUpHook::Follow(away.Length());
				}
				if (GetsNowhere(*actor, walks && ShouldAdvance(*actor, *a_plan, a_planner->request, away))) {
					SKSE::GetTaskInterface()->AddTask([handle = actor->GetHandle()] { TellScripts(handle.get().get(), "OnDoroBlocked"); });
				}
			}
		}

		// The handles of the previous game mean nothing in the next one.
		static void ForgetRequest()
		{
			const std::scoped_lock lock(_undeliveredLock);
			_undelivered.reset();
		}

		// Returns false without touching the game when its code is not the code that the
		// offsets above were read from.
		static bool Install()
		{
			constexpr std::size_t kPlanSize = 0x370;  // 376 on 1.5.97, longer on later versions
			static constexpr std::array<std::uint8_t, 4> kReadOwner{ 0x48, 0x8B, 0x4E, 0xF8 };                         // mov rcx, [rsi-08]
			static constexpr std::array<std::uint8_t, 4> kReadTarget{ 0x48, 0x8D, 0x4E, 0x20 };                        // lea rcx, [rsi+20]
			static constexpr std::array<std::uint8_t, 6> kWriteHeading{ 0xF3, 0x41, 0x0F, 0x11, 0x76, 0x0C };          // movss [r14+0C], xmm6
			static constexpr std::array<std::uint8_t, 8> kWriteTurnWeight{ 0x41, 0xC7, 0x46, 0x14, 0, 0, 0x80, 0x3F };  // mov [r14+14], 1.0f
			constexpr std::array<GameCode::Code, 4> kPlanCode{ kReadOwner, kReadTarget, kWriteHeading, kWriteTurnWeight };

			// The Papyrus function hands its arguments to the actor function at the same place
			// in every version.
			constexpr std::size_t kCallOffset = 0xAD;
			constexpr std::array<std::uint8_t, 13> kPassArguments{
				0x48, 0x8B, 0xD0,                    // mov rdx, rax
				0x48, 0x8B, 0xCB,                    // mov rcx, rbx
				0xF3, 0x0F, 0x11, 0x4C, 0x24, 0x20,  // movss [rsp+20], xmm1
				0xE8                                 // call
			};

			const REL::Relocation<std::uintptr_t> plan{ RELOCATION_ID(41103, 42182) };
			const REL::Relocation<std::uintptr_t> papyrus{ RELOCATION_ID(53897, 54709) };
			REL::Relocation<std::uintptr_t> vtable{ RE::VTABLE_MovementPlannerAgentKeepOffset[1] };
			constexpr std::size_t kPlanIndex = 0x2;
			const auto planEntry = reinterpret_cast<const std::uintptr_t*>(vtable.address())[kPlanIndex];
			const auto call = papyrus.address() + kCallOffset;
			const GameCode::Code planCode{ reinterpret_cast<const std::uint8_t*>(plan.address()), kPlanSize };
			const GameCode::Code callCode{ reinterpret_cast<const std::uint8_t*>(call + 1 - kPassArguments.size()), kPassArguments.size() };
			if (planEntry != plan.address() || !GameCode::ContainsAll(planCode, kPlanCode) ||
				!std::ranges::equal(callCode, kPassArguments)) {
				return false;
			}

			_originalKeepOffset = SKSE::GetTrampoline().write_call<5>(call, KeepOffset);
			_originalPlan = vtable.write_vfunc(kPlanIndex, Plan);
			return true;
		}

	private:
		// Whether a step should bring Doro closer. Not while she still turns to the way she is
		// to go, nor when she stands right below a target that is higher up. Inside the
		// catch-up radius she is close enough even if she cannot come closer.
		static bool ShouldAdvance(const RE::Actor& a_doro, const PlannedMovement& a_plan, const FollowRequest& a_request,
			const RE::NiPoint3& a_away)
		{
			constexpr float kFacesTheWay = 0.8f;  // radians
			const float turn = std::remainder(a_plan.direction.z - a_doro.GetAngleZ(), 2.0f * std::numbers::pi_v<float>);
			return std::abs(turn) <= kFacesTheWay && a_away.Length() > a_request.catchUpRadius &&
			       std::hypot(a_away.x, a_away.y) > a_request.followRadius;
		}

		static bool GetsNowhere(const RE::Actor& a_doro, bool a_advances)
		{
			const auto place = a_doro.GetPosition();
			const std::scoped_lock lock(_stallWatchLock);
			return _stallWatch.Step(CatchUpHook::Seconds(), { place.x, place.y, place.z }, a_advances, CatchUpHook::RunSpeed());
		}

		static inline REL::Relocation<decltype(KeepOffset)> _originalKeepOffset;
		static inline REL::Relocation<decltype(Plan)> _originalPlan;
		static inline std::mutex _undeliveredLock;
		static inline std::optional<FollowRequest> _undelivered;
		static inline std::mutex _stallWatchLock;
		static inline StallWatch _stallWatch;
	};

	// The clock that the game times its actors by, in seconds. It gets the length of every frame
	// in which they move: less while a shout or a killing blow slows time down, nothing while
	// the game is paused. It starts at 0 with the game, and over again after 100000 seconds.
	float GetGameSeconds(RE::StaticFunctionTag*)
	{
		static const REL::Relocation<float*> seconds{ RELOCATION_ID(517949, 404474) };
		return *seconds;
	}

	// A global native bool function whose first argument is an actor. CommonLibSSE's own
	// version looks for the script VM at a fixed place in SkyrimVM, which moved in 1.7.104:
	// there it cannot name the Actor type and follows whatever is at the old place when it
	// unpacks the actor. This one only uses the VM that the game hands over.
	template <class... Args>
	class ActorFunction final : public RE::BSScript::NF_util::NativeFunctionBase
	{
	public:
		using RawType = RE::BSScript::TypeInfo::RawType;
		using Callback = bool (*)(RE::Actor*, Args...);

		ActorFunction(std::string_view a_name, RawType a_actorType, Callback a_callback) :
			NativeFunctionBase(a_name, "DoroCollision"sv, true, 1 + sizeof...(Args)),
			_callback(a_callback)
		{
			std::size_t i = 0;
			_descTable.entries[i++].second.SetType(a_actorType);
			((_descTable.entries[i++].second.SetType(RE::BSScript::GetRawType<Args>{}())), ...);
			_retType.SetType(RawType::kBool);
		}

		bool HasStub() const override { return true; }

		bool MarshallAndDispatch(
			RE::BSScript::Variable&,
			RE::BSScript::Internal::VirtualMachine& a_vm,
			RE::VMStackID,
			RE::BSScript::Variable& a_result,
			const RE::BSScript::StackFrame& a_frame) const override
		{
			const auto page = a_frame.GetPageForFrame();
			auto* actor = UnpackActor(a_vm, a_frame.GetStackFrameVariable(0, page));
			a_result.SetBool([&]<std::uint32_t... I>(std::integer_sequence<std::uint32_t, I...>) {
				return _callback(actor, a_frame.GetStackFrameVariable(I + 1, page).template Unpack<Args>()...);
			}(std::make_integer_sequence<std::uint32_t, sizeof...(Args)>{}));
			return true;
		}

	private:
		static RE::Actor* UnpackActor(
			RE::BSScript::Internal::VirtualMachine& a_vm,
			const RE::BSScript::Variable& a_variable)
		{
			constexpr auto kActorType = static_cast<RE::VMTypeID>(RE::Actor::FORMTYPE);
			const auto object = a_variable.GetObject();
			auto* policy = a_vm.GetObjectHandlePolicy();
			if (!object || !policy) {
				return nullptr;
			}

			const auto handle = object->GetHandle();
			return policy->HandleIsType(kActorType, handle) && policy->IsHandleObjectAvailable(handle) ?
				static_cast<RE::Actor*>(policy->GetObjectForHandle(kActorType, handle)) :
				nullptr;
		}

		Callback _callback;
	};

	bool RegisterPapyrus(RE::BSScript::IVirtualMachine* a_vm)
	{
		RE::BSTSmartPointer<RE::BSScript::ObjectTypeInfo> actorType;
		if (!a_vm || !a_vm->GetScriptObjectType(static_cast<RE::VMTypeID>(RE::Actor::FORMTYPE), actorType) || !actorType) {
			SKSE::log::critical("DoroCollision: the Actor script type was not found; Papyrus functions were not registered.");
			return false;
		}

		a_vm->BindNativeMethod(new ActorFunction<bool>(
			"SetCharacterCollisionDisabled"sv, actorType->GetRawType(), SetCharacterCollisionDisabled));
		a_vm->BindNativeMethod(new ActorFunction<>(
			"LiftFootIkHeightLimit"sv, actorType->GetRawType(), LiftFootIkHeightLimit));
		a_vm->BindNativeMethod(new RE::NativeFunction("GetGameSeconds"sv, "DoroCollision"sv, GetGameSeconds));
		g_scripts = a_vm;
		SKSE::log::info("DoroCollision: Papyrus functions registered.");
		return true;
	}

	void SetupLogging()
	{
		const auto logDir = SKSE::log::log_directory();
		if (!logDir) {
			return;
		}

		try {
			auto sink = std::make_shared<spdlog::sinks::basic_file_sink_mt>(
				(*logDir / "DoroCollision.log").string(), true);
			auto logger = std::make_shared<spdlog::logger>("DoroCollision", std::move(sink));
			spdlog::set_default_logger(std::move(logger));
			spdlog::set_pattern("[%Y-%m-%d %H:%M:%S.%e] [%l] %v");
			spdlog::set_level(spdlog::level::info);
			spdlog::flush_on(spdlog::level::info);
		} catch (const std::exception& e) {
			std::fprintf(stderr, "DoroCollision: logging setup failed: %s\n", e.what());
		}
	}

	void OnMessage(SKSE::MessagingInterface::Message* a_message)
	{
		if (!a_message) {
			return;
		}

		using Message = SKSE::MessagingInterface;
		if (a_message->type == Message::kPreLoadGame || a_message->type == Message::kNewGame) {
			KeepOffsetHook::ForgetRequest();
			return;
		}

		if (a_message->type == Message::kPostLoadGame) {
			// SKSE sends this after a failed load too. The pointer itself is the result.
			if (a_message->data) {
				TellScriptsGameLoaded();
			}
			return;
		}

		if (a_message->type != Message::kDataLoaded) {
			return;
		}

		auto* dataHandler = RE::TESDataHandler::GetSingleton();
		g_doroBase = dataHandler ?
			dataHandler->LookupForm<RE::TESNPC>(kDoroLocalFormID, kDoroPluginName) :
			nullptr;
		if (!g_doroBase) {
			SKSE::log::critical(
				"DoroCollision: Doro NPC {:08X} was not found in {}; movement hooks were not installed.",
				kDoroLocalFormID,
				kDoroPluginName);
			return;
		}

		if (PlayerMovementHook::Install()) {
			SKSE::log::info(
				"DoroCollision: player/Doro movement hook installed for base {:08X}.",
				g_doroBase->GetFormID());
		} else {
			SKSE::log::critical(
				"DoroCollision: the player movement code is different in this game version; movement hook was not installed.");
		}

		if (FootIkHook::Install()) {
			SKSE::log::info("DoroCollision: the foot IK does not tilt Doro further than its body tilts by itself.");
		} else {
			SKSE::log::critical(
				"DoroCollision: the foot IK code is different in this game version; Doro catches on steep rocks more often.");
		}

		const bool follows = KeepOffsetHook::Install();
		if (follows) {
			SKSE::log::info("DoroCollision: Doro turns to the actor it follows and gets the follow requests that the game drops.");
		} else {
			SKSE::log::critical(
				"DoroCollision: the follow code is different in this game version; Doro does not turn while it follows and can miss a follow request.");
		}

		if (MoveStartHook::Install()) {
			SKSE::log::info("DoroCollision: Doro's animation is told the walking direction at every start.");
		} else {
			SKSE::log::critical(
				"DoroCollision: the animation event code is different in this game version; Doro can run with its walk backward.");
		}

		// The follow hook is what tells the speed hook how far away Doro is.
		if (follows && CatchUpHook::Install()) {
			SKSE::log::info("DoroCollision: Doro runs faster while the actor it follows is far away, and its scripts are told when it is blocked.");
		} else {
			SKSE::log::critical(
				"DoroCollision: the follow code or the movement speed code is different in this game version; Doro stays slower than the player and takes longer to notice that it is blocked.");
		}
	}
}

SKSEPluginLoad(const SKSE::LoadInterface* a_skse)
{
	SKSE::Init(a_skse);
	SetupLogging();
	SKSE::AllocTrampoline(128);

	g_updateLockOffset = ReadUpdateLockOffset();
	if (g_updateLockOffset) {
		SKSE::log::info("DoroCollision: animation graph lock found at {:02X}.", *g_updateLockOffset);
	} else {
		SKSE::log::critical(
			"DoroCollision: the animation graph lock was not found in this game version; foot IK stays unchanged.");
	}

	auto* papyrus = SKSE::GetPapyrusInterface();
	if (!papyrus || !papyrus->Register(RegisterPapyrus)) {
		SKSE::log::critical("DoroCollision: failed to register Papyrus functions.");
		return false;
	}

	auto* messaging = SKSE::GetMessagingInterface();
	if (!messaging || !messaging->RegisterListener(OnMessage)) {
		SKSE::log::critical("DoroCollision: failed to register the SKSE message listener.");
		return false;
	}

	SKSE::log::info("DoroCollision: loaded, waiting for game data.");
	return true;
}
