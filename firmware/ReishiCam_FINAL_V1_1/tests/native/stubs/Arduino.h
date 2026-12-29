#pragma once
#include <cstdint>
#include <cstddef>
#include <cstdio>
#define PROGMEM
extern unsigned long mockMillis;
inline unsigned long millis(){return mockMillis;}
inline void delay(unsigned long t){mockMillis+=t;}
struct SerialType{
    void begin(unsigned){} void print(const char*){} template<typename T> void println(T){} 
    template<typename... T> void printf(const char*,T...){}
};
struct ESPType {size_t getPsramSize(){return 8000000;}size_t getFreePsram(){return 4000000;}};
extern SerialType Serial;
extern ESPType ESP;
inline bool psramFound(){return true;}
