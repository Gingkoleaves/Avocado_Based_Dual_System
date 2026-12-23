// Host-only compatibility for the official Android hardware ABI header.
#pragma once
#include <bits/stdc++.h>
#ifndef __INTRODUCED_IN
#define __INTRODUCED_IN(api)
#endif
#ifndef __BIONIC_CAST
#define __BIONIC_CAST(kind, type, value) kind<type>(value)
#endif
