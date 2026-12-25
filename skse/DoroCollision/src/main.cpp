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
#include <optional>
#include <string_view>

#include <RE/Skyrim.h>
#include <SKSE/Logger.h>
#include <SKSE/SKSE.h>

#include <spdlog/sinks/basic_file_sink.h>
#include <spdlog/spdlog.h>

#include "GameCode.h"

using namespace std::literals;

SKSEPluginInfo(
	.Version = REL::Version{ 1, 3, 3, 0 },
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
	constexpr auto kDoroPluginName = "AE_StellarBlade_Doro.esp"sv;
	constexpr auto kNoCollisionFlag = static_cast<std::uint32_t>(RE::CFilter::Flag::kNoCollision);

	RE::TESNPC* g_doroBase = nullptr;
	std::atomic_bool g_loggedFirstSuppression = false;

	// Where BSAnimationGraphManager keeps its update lock: 98 on 1.5.97, A0 on 1.6.1170
	// and 1.7.104. Waiting on any other address never ends, so it is read from the game
	// itself. Set once while the plugin loads; empty if the game code looks different.
	std::optional<std::uint32_t> g_updateLockOffset;

	bool IsDoro(const RE::Actor* a_actor)
	{
		return a_actor && g_doroBase && a_actor->GetActorBase() == g_doroBase;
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

	bool IsDoroCollisionObject(RE::hkpRigidBody* a_collisionObject)
	{
		if (!a_collisionObject) {
			return false;
		}

		auto* collidedRef = RE::TESHavokUtilities::FindCollidableRef(
			a_collisionObject->collidable);
		if (!collidedRef || collidedRef->IsNot(RE::FormType::ActorCharacter)) {
			return false;
		}

		return IsDoro(static_cast<RE::Actor*>(collidedRef));
	}

	struct PlayerMovementHook
	{
		static void Thunk(RE::Actor* a_actor, float a_delta)
		{
			if (!a_actor || !a_actor->IsPlayerRef()) {
				Original(a_actor, a_delta);
				return;
			}

			auto* controller = a_actor->GetCharController();
			if (!controller || !controller->bumpedCharCollisionObject) {
				Original(a_actor, a_delta);
				return;
			}

			// Keep the Havok object alive while the original movement call runs.
			auto collisionObject = controller->bumpedCharCollisionObject;
			if (!IsDoroCollisionObject(collisionObject.get())) {
				Original(a_actor, a_delta);
				return;
			}

			auto& filterInfo = collisionObject->collidable.broadPhaseHandle.collisionFilterInfo;
		const bool wasAlreadyDisabled = (filterInfo & kNoCollisionFlag) != 0;
		filterInfo |= kNoCollisionFlag;

		Original(a_actor, a_delta);

		if (!wasAlreadyDisabled) {
			filterInfo &= ~kNoCollisionFlag;
		}

		if (!g_loggedFirstSuppression.exchange(true)) {
			SKSE::log::info("DoroCollision: suppressed the first player/Doro movement collision.");
		}
	}

		// Returns false without touching the game when the call to replace is not there.
		static bool Install()
		{
			REL::Relocation<std::uintptr_t> target{
				RELOCATION_ID(36359, 37350),
				REL::VariantOffset{ 0xF0, 0xFB, 0x0 }
			};
			constexpr std::uint8_t kCallRel32 = 0xE8;
			if (*reinterpret_cast<const std::uint8_t*>(target.address()) != kCallRel32) {
				return false;
			}

			Original = SKSE::GetTrampoline().write_call<5>(target.address(), Thunk);
			return true;
		}

		static inline REL::Relocation<decltype(Thunk)> Original;
	};

	// Whether an entry of a virtual function table is the one that this plugin was written
	// for. Another mod may have put its own function there first, as Open Animation Replacer does.
	bool IsReplaceable(const REL::Relocation<std::uintptr_t>& a_vtable, std::size_t a_index, REL::RelocationID a_expected)
	{
		const auto entry = reinterpret_cast<const std::uintptr_t*>(a_vtable.address())[a_index];
		const auto game = REL::Module::get().segment(REL::Segment::textx);
		return GameCode::IsReplaceable(entry, a_expected.address(), game.address(), game.size());
	}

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
				const float applied = _applied.load(std::memory_order_relaxed);
				a_update.deltaTime *= applied;
				if (WantedScale() != applied && !_applying.exchange(true)) {
					SKSE::GetTaskInterface()->AddTask([handle = a_actor->GetHandle()] { Apply(handle); });
				}
			}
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

		static std::optional<std::uintptr_t> ReadCallTarget(std::uintptr_t a_call)
		{
			constexpr std::size_t kCallSize = 5;
			return GameCode::ReadCallTarget(a_call, { reinterpret_cast<const std::uint8_t*>(a_call), kCallSize });
		}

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
			const auto* actor = skyrim_cast<RE::Actor*>(a_planner->Owner());
			const bool isDoro = IsDoro(actor);
			if (isDoro) {
				const std::scoped_lock lock(_undeliveredLock);
				if (_undelivered) {
					a_planner->request = *_undelivered;
					_undelivered.reset();
				}
			}

			_originalPlan(a_planner, a_step, a_plan);

			if (isDoro && a_plan->speed > 0.0f) {
				a_plan->facing.z = a_plan->direction.z;
				if (const auto target = a_planner->request.target.get()) {
					CatchUpHook::Follow(actor->GetPosition().GetDistance(target->GetPosition()));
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
		static inline REL::Relocation<decltype(KeepOffset)> _originalKeepOffset;
		static inline REL::Relocation<decltype(Plan)> _originalPlan;
		static inline std::mutex _undeliveredLock;
		static inline std::optional<FollowRequest> _undelivered;
	};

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
				"DoroCollision: the player movement call was not found in this game version; movement hook was not installed.");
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
			SKSE::log::info("DoroCollision: Doro runs faster while the actor it follows is far away.");
		} else {
			SKSE::log::critical(
				"DoroCollision: the follow code or the movement speed code is different in this game version; Doro stays slower than the player.");
		}
	}
}

SKSEPluginLoad(const SKSE::LoadInterface* a_skse)
{
	SKSE::Init(a_skse);
	SetupLogging();
	SKSE::AllocTrampoline(64);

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
