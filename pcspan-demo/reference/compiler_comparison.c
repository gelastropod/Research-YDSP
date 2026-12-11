#define _POSIX_C_SOURCE 200809L
#include "fde.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static uint64_t clock_ns(void) {
    struct timespec stamp;
    if (clock_gettime(CLOCK_MONOTONIC, &stamp) != 0) exit(1);
    return (uint64_t)stamp.tv_sec * 1000000000 + stamp.tv_nsec;
}
int main(int argc, char **argv) {
    uint8_t input[4096], output[4096], expected[3][4096];
    const fde_scheme schemes[] = {FDE_ECB,FDE_XTS,FDE_RATCHET_XEX_BLAKE3};
    fde_keys keys;
    fde_default_keys(&keys);
    fde_worker *worker=fde_worker_new(&keys);
    if (!worker || argc != 2) return 1;
    FILE *fp=fopen(argv[1], "rb");
    if(!fp || fread(input,1,4096,fp)!=4096) return 1;
    fclose(fp);
    for (int m=0;m<3;++m) {
        if(fde_encrypt(worker,schemes[m],input,NULL,0,256,expected[m],NULL)!=0) return 1;
    }
    for (int t=0;t<9;++t) {
        for(int step=0;step<3;++step){
            int m=(t+step)%3;
            for(int i=0;i<256;++i) {
                if(fde_encrypt(worker,schemes[m],input,NULL,0,256,output,NULL)!=0) return 1;
            }
            uint64_t start=clock_ns();
            for(int i=0;i<1024;++i)
                if(fde_encrypt(worker,schemes[m],input,NULL,0,256,output,NULL)!=0) return 1;
            uint64_t end=clock_ns();
            if(memcmp(output,expected[m],4096)!=0) return 1;
            printf("%d,%d,%.6f\n", t,m,(end-start)/1024.0/1000.0);
        }
    }
    fde_worker_free(worker);
    return 0;
}
