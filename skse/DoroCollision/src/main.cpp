#include <array>
#include <atomic>
#include <cstdio>
#include <exception>
#include <filesystem>
#include <limits>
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
	.Version = REL::Version{ 1, 3, 1, 0 },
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
		if (!a_collisionObject || !g_doroBase) {
			return false;
		}

		auto* collidedRef = RE::TESHavokUtilities::FindCollidableRef(
			a_collisionObject->collidable);
		if (!collidedRef || collidedRef->IsNot(RE::FormType::ActorCharacter)) {
			return false;
		}

		auto* collidedActor = static_cast<RE::Actor*>(collidedRef);
		return collidedActor->GetActorBase() == g_doroBase;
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
		if (!a_message || a_message->type != SKSE::MessagingInterface::kDataLoaded) {
			return;
		}

		auto* dataHandler = RE::TESDataHandler::GetSingleton();
		g_doroBase = dataHandler ?
			dataHandler->LookupForm<RE::TESNPC>(kDoroLocalFormID, kDoroPluginName) :
			nullptr;
		if (!g_doroBase) {
			SKSE::log::critical(
				"DoroCollision: Doro NPC {:08X} was not found in {}; movement hook was not installed.",
				kDoroLocalFormID,
				kDoroPluginName);
			return;
		}

		if (!PlayerMovementHook::Install()) {
			SKSE::log::critical(
				"DoroCollision: the player movement call was not found in this game version; movement hook was not installed.");
			return;
		}
		SKSE::log::info(
			"DoroCollision: player/Doro movement hook installed for base {:08X}.",
			g_doroBase->GetFormID());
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
