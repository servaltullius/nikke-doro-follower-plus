#include <atomic>
#include <cstdio>
#include <exception>
#include <filesystem>
#include <string_view>

#include <RE/Skyrim.h>
#include <SKSE/Logger.h>
#include <SKSE/SKSE.h>

#include <spdlog/sinks/basic_file_sink.h>
#include <spdlog/spdlog.h>

using namespace std::literals;

SKSEPluginInfo(
	.Version = REL::Version{ 1, 1, 3, 0 },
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

	bool SetCharacterCollisionDisabled(
		RE::StaticFunctionTag*,
		RE::Actor* a_actor,
		bool a_disabled)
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

		static void Install()
		{
			REL::Relocation<std::uintptr_t> target{
				RELOCATION_ID(36359, 37350),
				REL::VariantOffset{ 0xF0, 0xFB, 0x0 }
			};
			Original = SKSE::GetTrampoline().write_call<5>(target.address(), Thunk);
		}

		static inline REL::Relocation<decltype(Thunk)> Original;
	};

	bool RegisterPapyrus(RE::BSScript::IVirtualMachine* a_vm)
	{
		if (!a_vm) {
			return false;
		}

		a_vm->RegisterFunction(
			"SetCharacterCollisionDisabled"sv,
			"DoroCollision"sv,
			SetCharacterCollisionDisabled);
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

		PlayerMovementHook::Install();
		SKSE::log::info(
			"DoroCollision: player/Doro movement hook installed for base {:08X} (build 2).",
			g_doroBase->GetFormID());
	}
}

SKSEPluginLoad(const SKSE::LoadInterface* a_skse)
{
	SKSE::Init(a_skse);
	SetupLogging();
	SKSE::AllocTrampoline(64);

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

	SKSE::log::info("DoroCollision: loaded (build 2), waiting for game data.");
	return true;
}
