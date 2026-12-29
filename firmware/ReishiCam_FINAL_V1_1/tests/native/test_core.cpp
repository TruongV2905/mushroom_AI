#include <cassert>
#include <iostream>
#include <fstream>
#include <vector>
#include <cstring>
#include "af_driver.h"
#include "jpeg_check.h"

unsigned long mockMillis=0;
SerialType Serial;
ESPType ESP;
static int regs[65536];
static int failAt=-1;
static bool stall=false;
static int readFail=-1;
static int readReg(sensor_t*,int reg,int){return reg==readFail?-1:regs[reg];}
static int writeReg(sensor_t*,int reg,int,int value){
    if(reg==failAt)return -1;
    regs[reg]=value;
    if(reg==0x3000 && value==0)regs[0x3029]=0x70;
    if(reg==0x3022 && value!=0 && !stall){
        regs[0x3023]=0;
        if(value==0x03)regs[0x3029]=0x10;
    }
    return 0;
}
int main(int argc,char** argv){
    assert(argc==2);
    std::ifstream file(argv[1],std::ios::binary);
    std::vector<uint8_t> jpeg((std::istreambuf_iterator<char>(file)),{});
    unsigned w=0,h=0;
    assert(jpegDimensions(jpeg.data(),jpeg.size(),w,h) && w==2560 && h==1920);
    assert(!jpegDimensions(jpeg.data(),jpeg.size()-1,w,h));
    auto bad=jpeg;bad[2]=0x00;
    assert(!jpegDimensions(bad.data(),bad.size(),w,h));
    bad=jpeg;bad[4]=0xff;bad[5]=0xff;
    assert(!jpegDimensions(bad.data(),bad.size(),w,h));
    for(size_t n=0;n<jpeg.size();n+=1003)
        if(n!=jpeg.size())assert(!jpegDimensions(jpeg.data(),n,w,h));

    AfDriver af;
    sensor_t s={}; s.get_reg=readReg; s.set_reg=writeReg;
    regs[0x300a]=0x56;regs[0x300b]=0x40;
    assert(af.init(&s));assert(af.ready());
    assert(af.single(100));assert(af.pause());assert(af.continuous());
    stall=true; assert(!af.single(100)); assert(!strcmp(af.error(),"AF_ACK_TIMEOUT"));
    stall=false; regs[0x3023]=0;
    failAt=0x8005;assert(!af.init(&s));assert(!af.ready());
    assert(!strcmp(af.error(),"AF_FIRMWARE_WRITE_FAILED"));
    failAt=-1;assert(af.init(&s));
    readFail=0x3023;assert(!af.single(100));assert(!strcmp(af.error(),"AF_SCCB_READ"));
    readFail=-1;af.reset();assert(!af.ready());assert(!af.single(100));
    regs[0x300a]=0x24;assert(!af.init(&s));assert(!strcmp(af.error(),"NOT_OV5640"));
    std::cout<<"PASS: JPEG header/dimensions/truncation and AF init/commands/errors (mock SCCB)\n";
}
