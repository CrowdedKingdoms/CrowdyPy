#pragma once

#include <functional>
#include <optional>
#include <string>
#include <string_view>
#include <utility>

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

 private:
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
