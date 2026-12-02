#include <curl/curl.h>

#include <cstddef>
#include <mutex>
#include <vector>

#include "crowdy/graphql/errors.hpp"
#include "crowdy/graphql/http.hpp"

namespace crowdy::graphql {

namespace {

/// The body as it arrives, decompressed, and where it stops.
struct BodySink {
  std::string body;
  std::size_t max = kDefaultMaxResponseBytes;
  bool tooLarge = false;
};

std::size_t writeCallback(char* data, std::size_t size, std::size_t nmemb, void* userdata) {
  auto* sink = static_cast<BodySink*>(userdata);
  const std::size_t n = size * nmemb;
  // A compressed body can expand far past what was sent: count what libcurl hands over.
  if (n > sink->max - sink->body.size()) {
    sink->tooLarge = true;
    return 0;  // CURLE_WRITE_ERROR
  }
  sink->body.append(data, n);
  return n;
}

/// Requests use http or https only, and no redirect is followed.
///
/// NO REDIRECT IS FOLLOWED (0.96.0). Until 0.96.0 the transport followed up to five
/// redirects, to any http or https host (from https, to any https host). Every request
/// carries the player's bearer token and a GraphQL body, which for a sign-in holds a
/// password. A 307 or 308 sends the same body to wherever Location says, on every libcurl;
/// the Authorization header went along to another host before libcurl 7.58.0 and to another
/// port or scheme of the same host before 7.83.0. The re-discovery probe is such a request:
/// it carries the bearer to the shared origin, and whatever answered there could send it
/// on. An Application API endpoint does not redirect, and a client is moved by a
/// WRONG_DATACENTER answer, a re-discovery or a refresh, each of which is held to
/// graphql::whyNotFollow. A 3xx is returned to the caller as the status it is.
///
/// The redirect protocols are still limited, so that a build that turned redirects back on
/// by mistake could not leave http and https.
void limitProtocols(CURL* curl, const std::string& url) {
  const bool secure = url.rfind("https://", 0) == 0;
#if LIBCURL_VERSION_NUM >= 0x075500  // 7.85.0
  curl_easy_setopt(curl, CURLOPT_PROTOCOLS_STR, "http,https");
  curl_easy_setopt(curl, CURLOPT_REDIR_PROTOCOLS_STR, secure ? "https" : "http,https");
#else
  curl_easy_setopt(curl, CURLOPT_PROTOCOLS, static_cast<long>(CURLPROTO_HTTP | CURLPROTO_HTTPS));
  curl_easy_setopt(curl, CURLOPT_REDIR_PROTOCOLS,
                   static_cast<long>(secure ? CURLPROTO_HTTPS : (CURLPROTO_HTTP | CURLPROTO_HTTPS)));
#endif
  curl_easy_setopt(curl, CURLOPT_FOLLOWLOCATION, 0L);
}

/// The server's certificate is verified, and that it is for the host asked for.
///
/// These are libcurl's defaults, and they are said on every request all the same: a kept
/// handle is put back to its defaults by curl_easy_reset() between calls, so without these
/// lines what a request trusts would rest on a default staying what it is, in every libcurl
/// this is built against. A request carries the player's bearer token.
void verifyTls(CURL* curl) {
  curl_easy_setopt(curl, CURLOPT_SSL_VERIFYPEER, 1L);
  curl_easy_setopt(curl, CURLOPT_SSL_VERIFYHOST, 2L);
}

/// The time allowed for the connection, apart from the request's (0.96.0, cks-minecraft-mod
/// MC-42; HttpRequest::connectTimeoutMs): the name looked up, the TCP connection made and
/// the TLS handshake done, which is what libcurl's connect timeout covers. Never longer
/// than the request's. When it runs out libcurl reports the same code as for the request's
/// timeout, and didNotReach() tells the two apart by whether a connection was ever made.
/// 0 or less sets none: curl_easy_reset() left libcurl's own default, which is longer than
/// any request timeout in use, so the request's timeout alone ends the call, as before
/// 0.96.0.
void limitConnectTime(CURL* curl, const HttpRequest& request) {
  if (request.connectTimeoutMs <= 0) return;
  long connect = request.connectTimeoutMs;
  if (request.timeoutMs > 0 && connect > request.timeoutMs) connect = request.timeoutMs;
  curl_easy_setopt(curl, CURLOPT_CONNECTTIMEOUT_MS, connect);
}

/// libcurl calls this about once a second even while the transfer is idle, so a
/// cancelled request ends within a second, waiting on the server or not.
int cancelCallback(void* userdata, curl_off_t, curl_off_t, curl_off_t, curl_off_t) {
  return static_cast<const CancelToken*>(userdata)->cancelled() ? 1 : 0;
}

/// How many idle handles a transport keeps between calls. Each keeps the connections it
/// made (to the API instance and to the shared origin, as a rule) and what it resolved, so
/// this bounds the sockets a transport holds while nothing is in flight. Calls in flight are
/// not bounded by it: a call that finds no idle handle makes one, as every call did before
/// 0.96.0, and a handle returned to a full pool is freed.
constexpr std::size_t kMaxIdleHandles = 8;

/// How long a kept connection may sit idle and still be used, in seconds (CURLOPT_MAXAGE_CONN,
/// libcurl 7.65.0 and later; libcurl's own default is 118). Past it libcurl opens a new
/// connection for the call and closes the old one.
///
/// WHY IT IS BELOW THE DEFAULT. A server closes a connection that has been idle too long.
/// A request sent on a kept connection at that moment is read by nobody, or is read and
/// never answered, and libcurl then sends it once more on a new connection (see the class
/// comment). The way to stay out of that is to stop using an idle connection before the
/// far side closes it.
///
/// Measured on the dev tier on December 1, 2026 (20:07 to 20:20 UTC), read-only, 20 requests
/// in all: one easy handle, libcurl 8.5.0 over HTTP/2, `{ __typename }`, idle for a set time
/// between two calls, CURLOPT_MAXAGE_CONN raised to 900 so that libcurl did not close first,
/// and CURLINFO_NUM_CONNECTS of the second call read (0 is a reused connection).
///
///   idle seconds             5   15   30   35   40   45   50   55   60   120   300
///   the shared origin        R   R    R    R    R    R    R    R    new  new   new
///   one instance's address   R   R    R    .    .    .    .    .    R    R     new
///
/// (R reused, new re-made, . not measured.) The shared origin closes an idle connection
/// between 55 and 60 seconds, an instance between 120 and 300. 30 is half of the shorter:
/// well clear of it, and of a tier that was not measured (test and prod were not). Raise it
/// only with a new measurement, and never to the measured edge.
constexpr long kMaxIdleConnectionSeconds = 30;

/// Whether a failed call did not REACH its address: the name did not resolve, nothing
/// accepted the connection, the TLS handshake failed, or the time ran out before there was
/// a connection to send on (the connect timeout, or the request's own when that is all
/// there is). What a handle kept is then about an address that is not there.
/// A failure after that (a reset, an empty reply, a slow answer) is the server's, and
/// libcurl has already closed the one connection it happened on.
bool didNotReach(CURL* curl, CURLcode rc) {
  switch (rc) {
    case CURLE_COULDNT_RESOLVE_PROXY:
    case CURLE_COULDNT_RESOLVE_HOST:
    case CURLE_COULDNT_CONNECT:
    case CURLE_SSL_CONNECT_ERROR:
    case CURLE_PEER_FAILED_VERIFICATION:
#if LIBCURL_VERSION_NUM < 0x073e00  // before 7.62.0 this was a code of its own
    case CURLE_SSL_CACERT:
#endif
      return true;
    case CURLE_OPERATION_TIMEDOUT: {
      // libcurl has one timeout code. The time until the transfer was about to begin is 0
      // when the connection (and for https its handshake) was never completed.
      double pretransfer = 0;
      if (curl_easy_getinfo(curl, CURLINFO_PRETRANSFER_TIME, &pretransfer) != CURLE_OK) return false;
      return pretransfer <= 0;
    }
    default:
      return false;
  }
}

/// libcurl transport with a shared in-memory cookie jar (sticky
/// load-balancer cookies persist across requests within one transport).
///
/// IT KEEPS ITS CONNECTIONS BETWEEN CALLS (0.96.0, cks-minecraft-mod MC-44).
///
/// Until 0.96.0 every call made an easy handle and freed it, and a connection lives in the
/// handle that made it. So every call looked the name up, opened a TCP connection and made
/// a TLS handshake. Measured: one query to the upstream resolver per HTTP call, and a game
/// server making 30 calls a minute to two or three addresses paid a handshake each time to
/// an API instance that had just served it. The API instance terminates its own TLS, so
/// each handshake was work on the API's event loop.
///
/// Now a call takes an idle handle (the one returned last, whose connection is the
/// warmest), performs, and returns it with its options reset by curl_easy_reset(), which
/// keeps its live connections, its DNS cache and its TLS session cache. libcurl checks a
/// kept connection before it sends on it and opens a new one when the server has closed it;
/// when the server closes it under the request, before a byte of an answer, libcurl sends
/// the request once more on a new connection. A connection idle for
/// kMaxIdleConnectionSeconds is not used again, so that the usual cause of that (a server
/// closing a connection for its age) does not arise.
///
/// Connections are NOT shared between handles through the share object
/// (CURL_LOCK_DATA_CONNECT). libcurl's documentation of that option says sharing
/// connections between concurrent threads is not supported, and this transport is called
/// from many. A handle is used by one call at a time, so each handle's own connection and
/// DNS caches need no lock. The share object carries the cookies only, as before.
///
/// A call that did not reach its address (didNotReach) frees its handle and every idle
/// one: the next call, perhaps to another address after a re-discovery, resolves and
/// connects from nothing instead of trusting what was kept about an address that has gone.
class CurlTransport final : public IHttpTransport {
 public:
  CurlTransport() {
    static std::once_flag globalInit;
    std::call_once(globalInit, [] { curl_global_init(CURL_GLOBAL_DEFAULT); });
    share_ = curl_share_init();
    curl_share_setopt(share_, CURLSHOPT_SHARE, CURL_LOCK_DATA_COOKIE);
    curl_share_setopt(share_, CURLSHOPT_LOCKFUNC, lockCb);
    curl_share_setopt(share_, CURLSHOPT_UNLOCKFUNC, unlockCb);
    curl_share_setopt(share_, CURLSHOPT_USERDATA, this);
  }

  ~CurlTransport() override {
    // The handles first: each is attached to the share, which refuses to go while one is.
    dropIdle();
    if (share_) curl_share_cleanup(share_);
  }

  HttpResponse send(const HttpRequest& request) override {
    HttpOutcome outcome = perform(request);
#ifndef CROWDY_NO_EXCEPTIONS
    if (outcome.status.code == Errc::Timeout) {
      throw CrowdyTimeoutError(outcome.errorMessage);
    }
    if (outcome.status.code == Errc::Cancelled) {
      throw CrowdyCancelledError(outcome.errorMessage);
    }
    if (outcome.status.code == Errc::ResponseTooLarge) {
      throw CrowdyProtocolError(outcome.errorMessage);
    }
    if (!outcome.status.ok()) {
      throw CrowdyNetworkError(outcome.errorMessage);
    }
#endif
    return outcome.status.ok() ? std::move(outcome.response) : HttpResponse{};
  }

  HttpOutcome sendOutcome(const HttpRequest& request) noexcept override {
    return perform(request);
  }

 private:
  HttpOutcome perform(const HttpRequest& request) noexcept {
    HttpOutcome outcome;
    if (request.cancel && request.cancel->cancelled()) {
      outcome.status = Errc::Cancelled;
      outcome.errorMessage = "HTTP request cancelled: " + request.url;
      return outcome;
    }
    CURL* curl = takeHandle();
    if (!curl) {
      outcome.status = Errc::SocketError;
      outcome.errorMessage = "failed to initialize HTTP handle";
      return outcome;
    }

    BodySink sink;
    sink.max = request.maxResponseBytes;
    curl_slist* headers = nullptr;
    for (const auto& [k, v] : request.headers) {
      headers = curl_slist_append(headers, (k + ": " + v).c_str());
    }

    curl_easy_setopt(curl, CURLOPT_URL, request.url.c_str());
    curl_easy_setopt(curl, CURLOPT_HTTPHEADER, headers);
    if (request.method == "POST") {
      curl_easy_setopt(curl, CURLOPT_POSTFIELDS, request.body.c_str());
      curl_easy_setopt(curl, CURLOPT_POSTFIELDSIZE, static_cast<long>(request.body.size()));
    } else {
      curl_easy_setopt(curl, CURLOPT_CUSTOMREQUEST, request.method.c_str());
      if (!request.body.empty()) {
        curl_easy_setopt(curl, CURLOPT_POSTFIELDS, request.body.c_str());
        curl_easy_setopt(curl, CURLOPT_POSTFIELDSIZE, static_cast<long>(request.body.size()));
      }
    }
    curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, writeCallback);
    curl_easy_setopt(curl, CURLOPT_WRITEDATA, &sink);
    // Refused before the body is read when the server declares a larger one.
    curl_easy_setopt(curl, CURLOPT_MAXFILESIZE_LARGE, static_cast<curl_off_t>(sink.max));
    curl_easy_setopt(curl, CURLOPT_TIMEOUT_MS, request.timeoutMs);
    limitConnectTime(curl, request);
    limitProtocols(curl, request.url);
    verifyTls(curl);
    curl_easy_setopt(curl, CURLOPT_COOKIEFILE, "");  // enable the cookie engine
    curl_easy_setopt(curl, CURLOPT_SHARE, share_);
    curl_easy_setopt(curl, CURLOPT_ACCEPT_ENCODING, "");
#if LIBCURL_VERSION_NUM >= 0x074100  // 7.65.0
    curl_easy_setopt(curl, CURLOPT_MAXAGE_CONN, kMaxIdleConnectionSeconds);
#endif
    if (request.cancel) {
      curl_easy_setopt(curl, CURLOPT_NOPROGRESS, 0L);
      curl_easy_setopt(curl, CURLOPT_XFERINFOFUNCTION, cancelCallback);
      curl_easy_setopt(curl, CURLOPT_XFERINFODATA, &*request.cancel);
    }

    const CURLcode rc = curl_easy_perform(curl);
    long status = 0;
    curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &status);
    // Asked before the handle is freed or reset: it reads the handle's timings.
    const bool unreached = rc != CURLE_OK && didNotReach(curl, rc);
    if (unreached) {
      curl_easy_cleanup(curl);
      dropIdle();
    } else {
      returnHandle(curl);
    }
    // Only now: until the handle was freed or reset it pointed at this list.
    curl_slist_free_all(headers);

    if (rc == CURLE_OPERATION_TIMEDOUT) {
      outcome.status = Errc::Timeout;
      // The same code and the same kind of failure either way; the words say which time
      // ran out, since "nothing is there" and "it is slow" call for different things.
      outcome.errorMessage = (unreached ? "HTTP request timed out before a connection was made: "
                                        : "HTTP request timed out: ") +
                             request.url;
      return outcome;
    }
    if (rc == CURLE_ABORTED_BY_CALLBACK) {
      outcome.status = Errc::Cancelled;
      outcome.errorMessage = "HTTP request cancelled: " + request.url;
      return outcome;
    }
    if (sink.tooLarge || rc == CURLE_FILESIZE_EXCEEDED) {
      outcome.status = Errc::ResponseTooLarge;
      outcome.errorMessage = "HTTP response larger than " + std::to_string(sink.max) +
                             " bytes: " + request.url;
      return outcome;
    }
    if (rc != CURLE_OK) {
      outcome.status = Errc::SocketError;
      outcome.errorMessage =
          std::string("HTTP request failed: ") + curl_easy_strerror(rc);
      return outcome;
    }
    outcome.status = Errc::Ok;
    outcome.response =
        HttpResponse{static_cast<int>(status), std::move(sink.body)};
    return outcome;
  }

  /// An idle handle, or a new one. Null when libcurl cannot make one.
  CURL* takeHandle() {
    {
      std::lock_guard lock(poolMutex_);
      if (!idle_.empty()) {
        CURL* curl = idle_.back();
        idle_.pop_back();
        return curl;
      }
    }
    return curl_easy_init();
  }

  /// Keep a handle for the next call, or free it when the pool is full.
  void returnHandle(CURL* curl) {
    // Every option back to its default: the method, the headers, the body, the callbacks
    // and their pointers into the call that set them, so an idle handle holds nothing of
    // the call it served and the next call configures it as it would a new one. Its live
    // connections, its DNS cache, its TLS sessions and its attachment to the cookie share
    // stay.
    curl_easy_reset(curl);
    {
      std::lock_guard lock(poolMutex_);
      if (idle_.size() < kMaxIdleHandles) {
        idle_.push_back(curl);
        return;
      }
    }
    curl_easy_cleanup(curl);
  }

  /// Free every idle handle, and with each the connections and the names it kept.
  void dropIdle() {
    std::vector<CURL*> dropped;
    {
      std::lock_guard lock(poolMutex_);
      dropped.swap(idle_);
    }
    // Outside the lock: freeing a handle closes its sockets.
    for (CURL* curl : dropped) curl_easy_cleanup(curl);
  }

  static void lockCb(CURL*, curl_lock_data, curl_lock_access, void* userdata) {
    static_cast<CurlTransport*>(userdata)->shareMutex_.lock();
  }
  static void unlockCb(CURL*, curl_lock_data, void* userdata) {
    static_cast<CurlTransport*>(userdata)->shareMutex_.unlock();
  }

  CURLSH* share_ = nullptr;
  std::mutex shareMutex_;
  /// Idle handles, most recently returned last. A handle is in here or in one call's hands.
  std::mutex poolMutex_;
  std::vector<CURL*> idle_;
};

}  // namespace

std::shared_ptr<IHttpTransport> makeCurlTransport() { return std::make_shared<CurlTransport>(); }

}  // namespace crowdy::graphql
