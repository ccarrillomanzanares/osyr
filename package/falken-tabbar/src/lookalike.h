/* falken-tabbar — letters and signs drawn like a bracket, a bar, a corner or the bar's own separator dot. A page's
 * title could build a site of its own with them ("[bank.com]", "bank.com · Sign in"). The block between the markers
 * is the same, byte for byte, in cog's patch 0002 (osyr_clean_title drops them from the window title) and here
 * (tb_clean drops them from what the bar draws of a title); tests/browser_cases.py checks that they are the same and
 * runs both. Plain C, no library. */
#ifndef FALKEN_TABBAR_LOOKALIKE_H
#define FALKEN_TABBAR_LOOKALIKE_H

/* OSYR-LOOKALIKE-BEGIN */
/* Drawn like a bracket, a bar, a corner or a middle dot (after NFKC): lone Hangul jamo (NFKC joins those of a
 * syllable), Canadian syllabics, Bopomofo, a few CJK, kana, Runic, Lisu and modifier shapes, and every middle dot */
static int
osyr_lookalike(unsigned long u)
{
    static const unsigned long one[] = {
        0x00B7, 0x0387, 0x01C0, 0x01C1, 0x02C8, 0x02CC, 0x02D0, 0x02D1, 0x05C0, 0x0F0B, 0x16C1, 0x16EB, 0x16EC,
        0x16ED, 0x2022, 0x2027, 0x2219, 0x22C5, 0x2981, 0x2D4E, 0x2D4F, 0x2E31, 0x2E33, 0x3107, 0x3108, 0x3129,
        0x30B3, 0x30FB, 0x30FC, 0x4E28, 0x4E85, 0x5182, 0x5196, 0x51F5, 0x531A, 0x5338, 0x56D7, 0xA4F2, 0xA4F8,
        0xA4F9, 0xA4FA, 0xA4FB, 0xA78F, 0xFF65, 0xFF70, 0x10101, 0x1D16D};
    for (unsigned long i = 0; i < sizeof one / sizeof one[0]; i++)
        if (u == one[i])
            return 1;
    return (u >= 0x1400 && u <= 0x167F) || (u >= 0x18B0 && u <= 0x18FF) || (u >= 0x1100 && u <= 0x11FF) ||
           (u >= 0x3130 && u <= 0x318F) || (u >= 0xA960 && u <= 0xA97F) || (u >= 0xD7B0 && u <= 0xD7FF);
}
/* OSYR-LOOKALIKE-END */

#endif
