# Decision for the libcurl ws/wss configure probe, and where a Windows
# build keeps that probe's DLL.
#
# check_cxx_source_runs() stores a process that fails to start
# (FAILED_TO_RUN) as a failed test, the same as exit 1. On Windows the
# probe is linked against vcpkg's debug libcurl-d.dll, which is not on
# PATH, so CreateProcess fails and the transport used to be left out.
# makeCurlWebSocketTransport() already checks ws and wss at run time, so
# a probe that never ran is not evidence those protocols are missing.
# Exit 127 is the Unix form of the same failure: exec succeeded and the
# dynamic linker exited because a shared library was missing. The probe
# itself returns only 0 or 1.

function(crowdy_curl_ws_probe_result compiled exit_code available_var unverified_var)
  set(_available OFF)
  set(_unverified OFF)
  if(compiled)
    if(exit_code STREQUAL "FAILED_TO_RUN" OR exit_code STREQUAL "127")
      set(_available ON)
      set(_unverified ON)
    elseif(exit_code EQUAL 0)
      set(_available ON)
    endif()
  endif()
  set(${available_var} "${_available}" PARENT_SCOPE)
  set(${unverified_var} "${_unverified}" PARENT_SCOPE)
endfunction()

# Directories to search for a libcurl DLL. An import library in lib/ (or
# debug/lib/) contributes its sibling bin/. A DLL path contributes its own
# directory. Generator expressions and missing files are skipped.
function(crowdy_runtime_search_dirs out_var)
  set(dirs "")
  foreach(path IN LISTS ARGN)
    if(path STREQUAL "" OR path MATCHES "(^|-)NOTFOUND$" OR path MATCHES "\\$<")
      continue()
    endif()
    cmake_path(SET path NORMALIZE "${path}")
    if(NOT EXISTS "${path}")
      continue()
    endif()
    if(IS_DIRECTORY "${path}")
      list(APPEND dirs "${path}")
      continue()
    endif()
    cmake_path(GET path PARENT_PATH parent)
    cmake_path(GET parent FILENAME parent_name)
    if(parent_name STREQUAL "lib")
      cmake_path(GET parent PARENT_PATH prefix)
      list(APPEND dirs "${prefix}/bin")
    else()
      list(APPEND dirs "${parent}")
    endif()
  endforeach()
  if(dirs)
    list(REMOVE_DUPLICATES dirs)
  endif()
  set(${out_var} "${dirs}" PARENT_SCOPE)
endfunction()

function(crowdy_curl_library_paths out_var)
  set(paths "")
  if(TARGET CURL::libcurl)
    foreach(config IN ITEMS "" _DEBUG _RELEASE _RELWITHDEBINFO _MINSIZEREL)
      foreach(kind IN ITEMS IMPORTED_LOCATION IMPORTED_IMPLIB)
        get_target_property(loc CURL::libcurl "${kind}${config}")
        if(loc AND NOT loc MATCHES "(^|-)NOTFOUND$")
          list(APPEND paths "${loc}")
        endif()
      endforeach()
    endforeach()
  endif()
  foreach(var IN ITEMS CURL_LIBRARY CURL_LIBRARY_DEBUG CURL_LIBRARY_RELEASE
      CURL_LIBRARY_RELWITHDEBINFO CURL_LIBRARY_MINSIZEREL)
    if(DEFINED ${var} AND NOT "${${var}}" STREQUAL "" AND NOT "${${var}}" MATCHES "(^|-)NOTFOUND$")
      list(APPEND paths "${${var}}")
    endif()
  endforeach()
  set(${out_var} "${paths}" PARENT_SCOPE)
endfunction()

# Prepend existing directories to PATH for the current CMake process.
# The first directory stays at the front. Windows PATH uses ';'.
function(crowdy_prepend_env_path)
  set(items ${ARGN})
  if(NOT items)
    return()
  endif()
  list(REVERSE items)
  foreach(dir IN LISTS items)
    if(NOT dir OR NOT EXISTS "${dir}")
      continue()
    endif()
    if(WIN32)
      set(ENV{PATH} "${dir};$ENV{PATH}")
    else()
      set(ENV{PATH} "${dir}:$ENV{PATH}")
    endif()
  endforeach()
endfunction()
