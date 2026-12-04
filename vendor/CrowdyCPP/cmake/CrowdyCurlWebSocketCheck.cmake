# Whether a libcurl a consumer found can carry the WebSocket transport CrowdyCPP was built
# with (0.98.0). The package config asks this after find_dependency(CURL): a consumer that
# finds another libcurl than the build's (the system's, when CURL_INCLUDE_DIR and
# CURL_LIBRARY were not passed on) used to configure and link without a word, and the
# program then had no transport for hub connections and GraphQL subscriptions at run time.
#
#   crowdy_curl_websocket_problem(<out> <version> <protocols>)
#
# Sets <out> to why a libcurl of <version> that advertises <protocols> cannot carry the
# transport, or to "" when nothing known says so. An empty version or an empty protocol
# list means "not known" and is not a problem: FindCURL knows the protocols only when
# pkg-config, curl-config or curl's own package told it. The run-time check
# (graphql::curlWebSocketTransportAvailable) is the one that always knows.
#
#   crowdy_curl_known_protocols(<out>)
#
# Sets <out> to the protocols of the libcurl that find_package(CURL) found, or to "" when
# what CMake holds may describe another libcurl. FindCURL reads the list from pkg-config,
# and pkg-config answers for the libcurl IT knows: with CURL_INCLUDE_DIR and CURL_LIBRARY
# pointing at a libcurl of your own, the list is still the system's. So the list is taken
# only from curl's own CMake package (CURL_CONFIG), or from pkg-config when its libcurl
# has the version that was found and lives in the directory of the library that was found.
# A list taken for the wrong libcurl would refuse a build that is right.
function(crowdy_curl_known_protocols out)
  set(known "")
  if(CURL_CONFIG)
    set(known "${CURL_SUPPORTED_PROTOCOLS}")
  elseif(CURL_SUPPORTED_PROTOCOLS AND PC_CURL_VERSION AND PC_CURL_LIBDIR AND CURL_VERSION_STRING
         AND "${PC_CURL_VERSION}" VERSION_EQUAL "${CURL_VERSION_STRING}")
    foreach(library IN LISTS CURL_LIBRARIES CURL_LIBRARY CURL_LIBRARY_RELEASE)
      if(IS_ABSOLUTE "${library}")
        get_filename_component(directory "${library}" DIRECTORY)
        get_filename_component(directory "${directory}" REALPATH)
        get_filename_component(packaged "${PC_CURL_LIBDIR}" REALPATH)
        if(directory STREQUAL packaged)
          set(known "${CURL_SUPPORTED_PROTOCOLS}")
        endif()
      endif()
    endforeach()
  endif()
  set(${out} "${known}" PARENT_SCOPE)
endfunction()

function(crowdy_curl_websocket_problem out version protocols)
  set(problem "")
  if(version AND "${version}" VERSION_LESS "8.13.0")
    set(problem "libcurl ${version} is older than 8.13.0")
  elseif(protocols)
    string(TOUPPER "${protocols}" upper)
    string(REGEX REPLACE "[ \t\r\n,]+" ";" upper "${upper}")
    list(FIND upper "WS" ws)
    list(FIND upper "WSS" wss)
    if(ws EQUAL -1 OR wss EQUAL -1)
      set(problem "libcurl ${version} was built without the ws and wss protocols")
    endif()
  endif()
  set(${out} "${problem}" PARENT_SCOPE)
endfunction()
