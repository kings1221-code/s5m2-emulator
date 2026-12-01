/* Host-side decoder for stock V3.7 partitions. The AES primitives are
 * adapted from the research project's panasonic_aes5.c. */
#include <stdint.h>
#include <stddef.h>
#include <string.h>

static uint8_t box[256], inverse[256], products[4][256];

static uint8_t multiply(uint8_t a, uint8_t b) {
    uint8_t result = 0;
    for (unsigned i = 0; i < 8; i++) {
        if (b & 1) result ^= a;
        a = (uint8_t)((a << 1) ^ ((a & 128) ? 0x11b : 0));
        b >>= 1;
    }
    return result;
}

static uint8_t rotate(uint8_t value, unsigned count) {
    return (uint8_t)((value << count) | (value >> (8-count)));
}

static void initialize_tables(void) {
    static const uint8_t factors[4] = {14, 11, 13, 9};
    for (unsigned value = 0; value < 256; value++) {
        uint8_t reciprocal = value ? 1 : 0;
        for (unsigned power = 0; power < 254; power++)
            reciprocal = multiply(reciprocal, (uint8_t)value);
        uint8_t mapped = reciprocal ^ rotate(reciprocal, 1)
            ^ rotate(reciprocal, 2) ^ rotate(reciprocal, 3)
            ^ rotate(reciprocal, 4) ^ 0x63;
        box[value] = mapped;
        inverse[mapped] = (uint8_t)value;
        for (unsigned factor = 0; factor < 4; factor++)
            products[factor][value] = multiply((uint8_t)value, factors[factor]);
    }
}

static void expand_key(const uint8_t key[16], uint8_t schedule[176], unsigned rounds) {
    memcpy(schedule, key, 16);
    uint8_t constant = 1;
    for (unsigned position = 16; position < 16*(rounds+1); position += 4) {
        uint8_t temporary[4];
        memcpy(temporary, schedule+position-4, 4);
        if (position % 16 == 0) {
            uint8_t first = temporary[0];
            for (unsigned i = 0; i < 3; i++) temporary[i] = box[temporary[i+1]];
            temporary[3] = box[first];
            temporary[0] ^= constant;
            constant = multiply(constant, 2);
        }
        for (unsigned i = 0; i < 4; i++)
            schedule[position+i] = schedule[position-16+i] ^ temporary[i];
    }
}

static void decrypt_block(const uint8_t input[16], uint8_t output[16],
                          const uint8_t schedule[176], unsigned rounds) {
    uint8_t state[16], temporary[16];
    for (unsigned i = 0; i < 16; i++) state[i] = input[i] ^ schedule[16*rounds+i];
    for (int round = (int)rounds-1; round >= 0; round--) {
        for (unsigned i = 0; i < 16; i++)
            temporary[i] = inverse[state[(i+16-4*(i%4))%16]] ^ schedule[16*round+i];
        if (round == 0) {
            memcpy(state, temporary, 16);
        } else {
            for (unsigned column = 0; column < 16; column += 4)
                for (unsigned row = 0; row < 4; row++)
                    state[column+row] = products[0][temporary[column+row]]
                        ^ products[1][temporary[column+(row+1)%4]]
                        ^ products[2][temporary[column+(row+2)%4]]
                        ^ products[3][temporary[column+(row+3)%4]];
        }
    }
    memcpy(output, state, 16);
}

void v37_decode_cbc(uint8_t *data, size_t length, const uint8_t key[16],
                    const uint8_t iv[16]) {
    uint8_t schedule[176], previous[16], plain[16];
    initialize_tables();
    expand_key(key, schedule, 5);
    memcpy(previous, iv, 16);
    for (size_t i = 0; i < length; i += 16) {
        decrypt_block(data + i, plain, schedule, 5);
        for (unsigned j = 0; j < 16; ++j) plain[j] ^= previous[j];
        memcpy(previous, data + i, 16);
        memcpy(data + i, plain, 16);
    }
}
