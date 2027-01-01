#pragma once

#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "crowdy/domains/domain_base.hpp"
#include "crowdy/domains/portal.hpp"
#include "crowdy/generated/operations.hpp"

/// client.agents() — AI agent registration, revocable `cka_` credential management,
/// and headless runtime sign-in (`signIn` / `signInAsync`).
namespace crowdy::domains {

inline constexpr std::string_view kAgentCredentialPrefix = "cka_";

class AgentsAPI : public DomainBase {
 public:
  AgentsAPI(std::shared_ptr<graphql::GraphQLClient> gql, PortalAPI* portal)
      : DomainBase(std::move(gql)), portal_(portal) {}

  /// Exchange a revocable `cka_...` AI agent credential over HTTPS for a confined
  /// 30-minute app-scoped gameplay token and Ed25519 playerPass, and adopt it onto
  /// this client via PortalAPI::adoptAppToken.
  AppTokenResponse signIn(std::string_view appId, std::string_view agentKey,
                          int sessionTtlSeconds = 0) const {
    if (!agentKey.starts_with(kAgentCredentialPrefix)) {
#ifndef CROWDY_NO_EXCEPTIONS
      throw graphql::CrowdyError(
          "INVALID_ARGUMENT",
          "agents.signIn requires an AI agent credential starting with 'cka_'.");
#else
      return {};
#endif
    }
    graphql::RequestOptions options;
    options.bearer = std::string(agentKey);
    graphql::Json data = gql_->request(
        gen::agents::kSignInAgentIsolatedDocument,
        signInVars(appId, sessionTtlSeconds), "SignInAgent", options);
    AppTokenResponse answer = AppTokenResponse::fromJson(data["signInAgent"]);
    if (portal_ != nullptr) (void)portal_->adoptAppToken(answer);
    return answer;
  }

  void signInAsync(
      std::string_view appId, std::string_view agentKey, int sessionTtlSeconds,
      std::function<void(graphql::GraphQLOutcome, AppTokenResponse)> cb) const {
    if (!agentKey.starts_with(kAgentCredentialPrefix)) {
      graphql::GraphQLOutcome out;
      out.status = Errc::InvalidArgument;
      out.kind = graphql::GraphQLErrorKind::Protocol;
      out.errorMessage =
          "agents.signIn requires an AI agent credential starting with 'cka_'.";
      deliverAsync(
          std::move(out),
          [cb = std::move(cb)](graphql::GraphQLOutcome o) mutable {
            cb(std::move(o), AppTokenResponse{});
          });
      return;
    }
    graphql::RequestOptions options;
    options.bearer = std::string(agentKey);
    auto scope = asyncScope_;
    PortalAPI* portal = portal_;
    gql_->requestAsync(
        gen::agents::kSignInAgentIsolatedDocument,
        signInVars(appId, sessionTtlSeconds), "SignInAgent", options,
        [scope, portal, cb = std::move(cb)](graphql::GraphQLOutcome out) mutable {
          scope->run([&] {
            AppTokenResponse answer{};
            if (out.ok()) {
              answer = AppTokenResponse::fromJson(out.data["signInAgent"]);
              if (portal != nullptr) (void)portal->adoptAppToken(answer);
            }
            cb(std::move(out), std::move(answer));
          });
        });
  }

  /// List active person-owned AI agents belonging to the signed-in human session.
  graphql::Json list() const {
    return execUnwrap(gen::agents::kMyAgentsIsolatedDocument);
  }
  void listAsync(graphql::GraphQLCallback cb) const {
    execUnwrapAsync(gen::agents::kMyAgentsIsolatedDocument, graphql::JVal(), {},
                    std::move(cb));
  }

  /// Look up one person-owned AI agent by user id, or null.
  graphql::Json get(std::string_view userId) const {
    graphql::JVal vars;
    vars["userId"] = userId;
    return execUnwrap(gen::agents::kMyAgentIsolatedDocument, vars);
  }
  void getAsync(std::string_view userId, graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["userId"] = userId;
    execUnwrapAsync(gen::agents::kMyAgentIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// Register a new person-owned AI agent (`{ gamertag, disambiguation? }`).
  graphql::Json create(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kCreateMyAgentIsolatedDocument, vars);
  }
  void createAsync(const graphql::JVal& input,
                   graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(gen::agents::kCreateMyAgentIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// Rename, disable or enable a person-owned AI agent (`{ userId, gamertag?, disambiguation?, disabled? }`).
  graphql::Json update(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kUpdateMyAgentIsolatedDocument, vars);
  }
  void updateAsync(const graphql::JVal& input,
                   graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(gen::agents::kUpdateMyAgentIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// End every live session of one person-owned AI agent.
  bool endSessions(std::string_view userId) const {
    graphql::JVal vars;
    vars["userId"] = userId;
    return execUnwrap(gen::agents::kEndMyAgentSessionsIsolatedDocument, vars)
        .asBool();
  }
  void endSessionsAsync(
      std::string_view userId,
      std::function<void(graphql::GraphQLOutcome, bool)> cb) const {
    graphql::JVal vars;
    vars["userId"] = userId;
    execUnwrapAsync(
        gen::agents::kEndMyAgentSessionsIsolatedDocument, vars, {},
        [cb = std::move(cb)](graphql::GraphQLOutcome out) mutable {
          bool ok = out.ok() ? out.data.asBool() : false;
          cb(std::move(out), ok);
        });
  }

  /// Soft-delete a person-owned AI agent (CrowdyJS `delete`).
  bool remove(std::string_view userId) const {
    graphql::JVal vars;
    vars["userId"] = userId;
    return execUnwrap(gen::agents::kDeleteMyAgentIsolatedDocument, vars)
        .asBool();
  }
  void removeAsync(
      std::string_view userId,
      std::function<void(graphql::GraphQLOutcome, bool)> cb) const {
    graphql::JVal vars;
    vars["userId"] = userId;
    execUnwrapAsync(
        gen::agents::kDeleteMyAgentIsolatedDocument, vars, {},
        [cb = std::move(cb)](graphql::GraphQLOutcome out) mutable {
          bool ok = out.ok() ? out.data.asBool() : false;
          cb(std::move(out), ok);
        });
  }

  /// List revocable `cka_` credentials for a person-owned or org-owned AI agent.
  graphql::Json credentials(std::string_view agentUserId) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    return execUnwrap(gen::agents::kAgentCredentialsIsolatedDocument, vars);
  }
  void credentialsAsync(std::string_view agentUserId,
                        graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    execUnwrapAsync(gen::agents::kAgentCredentialsIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// Mint a new revocable `cka_` credential (`{ agentUserId, label?, appIds?, expiresAt? }`).
  graphql::Json createCredential(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kCreateAgentCredentialIsolatedDocument,
                      vars);
  }
  void createCredentialAsync(const graphql::JVal& input,
                             graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(gen::agents::kCreateAgentCredentialIsolatedDocument, vars,
                    {}, std::move(cb));
  }

  /// Revoke an AI agent `cka_` credential (and by default end its live sessions).
  bool revokeCredential(std::string_view agentCredentialId,
                        bool endSessions = true) const {
    graphql::JVal vars;
    vars["agentCredentialId"] = agentCredentialId;
    vars["endSessions"] = endSessions;
    return execUnwrap(gen::agents::kRevokeAgentCredentialIsolatedDocument, vars)
        .asBool();
  }
  void revokeCredentialAsync(
      std::string_view agentCredentialId, bool endSessions,
      std::function<void(graphql::GraphQLOutcome, bool)> cb) const {
    graphql::JVal vars;
    vars["agentCredentialId"] = agentCredentialId;
    vars["endSessions"] = endSessions;
    execUnwrapAsync(
        gen::agents::kRevokeAgentCredentialIsolatedDocument, vars, {},
        [cb = std::move(cb)](graphql::GraphQLOutcome out) mutable {
          bool ok = out.ok() ? out.data.asBool() : false;
          cb(std::move(out), ok);
        });
  }

  // ── Workstream A: Readiness, Consent, App Picker & Models ──────────────────

  /// Read the signed-in owner's AI agent readiness checklist, wallet balance, and app consents.
  graphql::Json readiness(const std::vector<std::string>& appIds = {}) const {
    graphql::JVal vars;
    if (!appIds.empty()) vars["appIds"] = stringArray(appIds);
    return execUnwrap(gen::agents::kMyAgentReadinessIsolatedDocument, vars);
  }
  void readinessAsync(const std::vector<std::string>& appIds,
                      graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    if (!appIds.empty()) vars["appIds"] = stringArray(appIds);
    execUnwrapAsync(gen::agents::kMyAgentReadinessIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// Record or revoke model provider-data consent for one app from a human session.
  graphql::Json setModelProviderConsent(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kSetMyModelProviderConsentIsolatedDocument,
                      vars);
  }
  void setModelProviderConsentAsync(const graphql::JVal& input,
                                    graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(gen::agents::kSetMyModelProviderConsentIsolatedDocument,
                    vars, {}, std::move(cb));
  }

  /// Search live apps admitting external person-owned AI agents.
  graphql::Json externalAgentApps(std::string_view query = {},
                                  int limit = 0) const {
    graphql::JVal vars;
    if (!query.empty()) vars["query"] = query;
    if (limit > 0) vars["limit"] = limit;
    return execUnwrap(gen::agents::kExternalAgentAppsIsolatedDocument, vars);
  }
  void externalAgentAppsAsync(std::string_view query, int limit,
                              graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    if (!query.empty()) vars["query"] = query;
    if (limit > 0) vars["limit"] = limit;
    execUnwrapAsync(gen::agents::kExternalAgentAppsIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// List active billable models available for an agent's defaultModel setting.
  graphql::Json availableModels(std::string_view appId = {}) const {
    graphql::JVal vars;
    if (!appId.empty()) vars["appId"] = appId;
    return execUnwrap(gen::agents::kAvailableAgentModelsIsolatedDocument, vars);
  }
  void availableModelsAsync(std::string_view appId,
                            graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    if (!appId.empty()) vars["appId"] = appId;
    execUnwrapAsync(gen::agents::kAvailableAgentModelsIsolatedDocument, vars,
                    {}, std::move(cb));
  }

  // ── Workstream B: Per-Agent Access Control Lists ───────────────────────────

  /// List explicit ALLOWLIST controller entries for one owned AI agent.
  graphql::Json controllers(std::string_view agentUserId) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    return execUnwrap(gen::agents::kAgentControllersIsolatedDocument, vars);
  }
  void controllersAsync(std::string_view agentUserId,
                        graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    execUnwrapAsync(gen::agents::kAgentControllersIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// List AI agents owned by other players that the signed-in user may control.
  graphql::Json controlledAgents() const {
    return execUnwrap(gen::agents::kMyControlledAgentsIsolatedDocument);
  }
  void controlledAgentsAsync(graphql::GraphQLCallback cb) const {
    execUnwrapAsync(gen::agents::kMyControlledAgentsIsolatedDocument,
                    graphql::JVal(), {}, std::move(cb));
  }

  /// Set an owned AI agent's controller access mode and mode-level scopes.
  graphql::Json setAccessMode(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kSetAgentAccessModeIsolatedDocument, vars);
  }
  void setAccessModeAsync(const graphql::JVal& input,
                          graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(gen::agents::kSetAgentAccessModeIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// Grant or update an ALLOWLIST controller entry on an owned AI agent.
  graphql::Json grantController(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kGrantAgentControllerIsolatedDocument, vars);
  }
  void grantControllerAsync(const graphql::JVal& input,
                            graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(gen::agents::kGrantAgentControllerIsolatedDocument, vars,
                    {}, std::move(cb));
  }

  /// Revoke a delegated controller entry from an owned AI agent.
  bool revokeController(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kRevokeAgentControllerIsolatedDocument, vars)
        .asBool();
  }
  void revokeControllerAsync(
      const graphql::JVal& input,
      std::function<void(graphql::GraphQLOutcome, bool)> cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(
        gen::agents::kRevokeAgentControllerIsolatedDocument, vars, {},
        [cb = std::move(cb)](graphql::GraphQLOutcome out) mutable {
          bool ok = out.ok() ? out.data.asBool() : false;
          cb(std::move(out), ok);
        });
  }

  /// Agent app-token only: read this agent's candidate controller policy for the token's app.
  graphql::Json myControllerPolicy(std::string_view appId = {}) const {
    graphql::JVal vars;
    if (!appId.empty()) vars["appId"] = appId;
    return execUnwrap(gen::agents::kMyControllerPolicyIsolatedDocument, vars);
  }
  void myControllerPolicyAsync(std::string_view appId,
                               graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    if (!appId.empty()) vars["appId"] = appId;
    execUnwrapAsync(gen::agents::kMyControllerPolicyIsolatedDocument, vars, {},
                    std::move(cb));
  }

  // ── Workstream C: Remote Command Queue & Live Telemetry ────────────────────

  /// Queue a structured remote command for an AI agent (owner or authorized controller).
  graphql::Json sendCommand(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kSendAgentCommandIsolatedDocument, vars);
  }
  void sendCommandAsync(const graphql::JVal& input,
                        graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(gen::agents::kSendAgentCommandIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// List recent remote commands and execution outcomes for an AI agent.
  graphql::Json commands(std::string_view agentUserId, int limit = 0,
                         std::string_view status = {},
                         std::string_view appId = {}) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    if (limit > 0) vars["limit"] = limit;
    if (!status.empty()) vars["status"] = status;
    if (!appId.empty()) vars["appId"] = appId;
    return execUnwrap(gen::agents::kAgentCommandsIsolatedDocument, vars);
  }
  void commandsAsync(std::string_view agentUserId, int limit,
                     std::string_view status, std::string_view appId,
                     graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    if (limit > 0) vars["limit"] = limit;
    if (!status.empty()) vars["status"] = status;
    if (!appId.empty()) vars["appId"] = appId;
    execUnwrapAsync(gen::agents::kAgentCommandsIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// Agent app-token only: poll pending remote commands and transition queued commands to acked.
  graphql::Json pollCommands(int limit = 0) const {
    graphql::JVal vars;
    if (limit > 0) vars["limit"] = limit;
    return execUnwrap(gen::agents::kPollAgentCommandsIsolatedDocument, vars);
  }
  void pollCommandsAsync(int limit, graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    if (limit > 0) vars["limit"] = limit;
    execUnwrapAsync(gen::agents::kPollAgentCommandsIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// Agent app-token only: report execution status and summary for a polled remote command.
  graphql::Json ackCommand(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kAckAgentCommandIsolatedDocument, vars);
  }
  void ackCommandAsync(const graphql::JVal& input,
                       graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(gen::agents::kAckAgentCommandIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// Agent app-token only: publish a live telemetry heartbeat for Studio status cards.
  graphql::Json reportHeartbeat(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kReportAgentHeartbeatIsolatedDocument, vars);
  }
  void reportHeartbeatAsync(const graphql::JVal& input,
                            graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(gen::agents::kReportAgentHeartbeatIsolatedDocument, vars,
                    {}, std::move(cb));
  }

  /// Read the latest live heartbeat status and saved waypoints for an AI agent.
  graphql::Json liveStatus(std::string_view agentUserId,
                           std::string_view appId = {}) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    if (!appId.empty()) vars["appId"] = appId;
    return execUnwrap(gen::agents::kAgentLiveStatusIsolatedDocument, vars);
  }
  void liveStatusAsync(std::string_view agentUserId, std::string_view appId,
                       graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    if (!appId.empty()) vars["appId"] = appId;
    execUnwrapAsync(gen::agents::kAgentLiveStatusIsolatedDocument, vars, {},
                    std::move(cb));
  }

  // ── Workstream D: Per-Agent Costs, Spend Caps & Activity Audit ─────────────

  /// Read owner-session per-agent model/platform usage breakdown and active caps.
  graphql::Json usage(std::string_view agentUserId,
                      std::string_view appId = {}, int windowDays = 0,
                      int recentLimit = 0) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    if (!appId.empty()) vars["appId"] = appId;
    if (windowDays > 0) vars["windowDays"] = windowDays;
    if (recentLimit > 0) vars["recentLimit"] = recentLimit;
    return execUnwrap(gen::agents::kMyAgentUsageIsolatedDocument, vars);
  }
  void usageAsync(std::string_view agentUserId, std::string_view appId,
                  int windowDays, int recentLimit,
                  graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    if (!appId.empty()) vars["appId"] = appId;
    if (windowDays > 0) vars["windowDays"] = windowDays;
    if (recentLimit > 0) vars["recentLimit"] = recentLimit;
    execUnwrapAsync(gen::agents::kMyAgentUsageIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// Set or clear per-agent UTC-day and UTC-month model spend caps (micro-USD).
  graphql::Json setSpendCap(const graphql::JVal& input) const {
    graphql::JVal vars;
    vars["input"] = input;
    return execUnwrap(gen::agents::kSetAgentSpendCapIsolatedDocument, vars);
  }
  void setSpendCapAsync(const graphql::JVal& input,
                        graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["input"] = input;
    execUnwrapAsync(gen::agents::kSetAgentSpendCapIsolatedDocument, vars, {},
                    std::move(cb));
  }

  /// Read chronological sign-in, credential, ACL, pause, and spend-cap audit events.
  graphql::Json auditEvents(std::string_view agentUserId, int limit = 0) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    if (limit > 0) vars["limit"] = limit;
    return execUnwrap(gen::agents::kAgentAuditEventsIsolatedDocument, vars);
  }
  void auditEventsAsync(std::string_view agentUserId, int limit,
                        graphql::GraphQLCallback cb) const {
    graphql::JVal vars;
    vars["agentUserId"] = agentUserId;
    if (limit > 0) vars["limit"] = limit;
    execUnwrapAsync(gen::agents::kAgentAuditEventsIsolatedDocument, vars, {},
                    std::move(cb));
  }

 private:
  static graphql::JVal stringArray(const std::vector<std::string>& items) {
    graphql::JArray arr;
    arr.reserve(items.size());
    for (const auto& s : items) arr.emplace_back(s);
    return graphql::JVal(std::move(arr));
  }

  static graphql::JVal signInVars(std::string_view appId,
                                  int sessionTtlSeconds) {
    graphql::JVal vars;
    vars["input"]["appId"] = appId;
    if (sessionTtlSeconds > 0) {
      vars["input"]["sessionTtlSeconds"] = sessionTtlSeconds;
    }
    return vars;
  }

  PortalAPI* portal_;
};

}  // namespace crowdy::domains
