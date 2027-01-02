#!/usr/bin/perl
#
# mario3_mid.pl - mario3.nes (Super Mario Bros. 3) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use KondoSound;

load('mario3.nes', 0x8000 => 30, 0xa000 => 28, 0xc000 => 29, 0xe000 => 31);

# 01 to c0 are the songs the game puts in $04F5, f1 to f7 bits 0 to 6 of $04F4.  The names follow the disassembly by Southbird
my %titles = (1 => 'World 1', 2 => 'World 2', 3 => 'World 3', 4 => 'World 4', 5 => 'World 5', 6 => 'World 6', 7 => 'World 7',
              8 => 'World 8', 9 => 'Coin Heaven', 0xa => 'Starman', 0xb => 'Warp Whistle', 0xc => 'Music Box',
              0xd => "King's Room", 0xe => 'Bonus Game', 0xf => 'Ending', 0x10 => 'Overworld 1', 0x20 => 'Underground',
              0x30 => 'Underwater', 0x40 => 'Fortress', 0x50 => 'Boss', 0x60 => 'Airship', 0x70 => 'Hammer Bros.',
              0x80 => 'Toad House', 0x90 => 'Overworld 2', 0xa0 => 'P-Switch', 0xb0 => 'Bowser', 0xc0 => "Bowser's Letter",
              0xf1 => 'Player Dies', 0xf2 => 'Game Over', 0xf3 => 'Boss Clear', 0xf4 => 'World Clear', 0xf5 => 'Bowser Falls',
              0xf6 => 'Course Clear', 0xf7 => 'Time Warning');
my %songs;
foreach my $song (keys %titles) {
  $songs{$song} = [$titles{$song}, $song > 0xf0 ? (0xa740, 0xa76c, [[$song - 0xf1]])
                                 : $song < 0x10 ? (0xa740, 0xa76c, chain(0xa86c, 0xa87b, 0xa88a, $song))
                                 : (0xb400, 0xb42d, chain(0xb52f, 0xb53b, 0xb547, $song >> 4))];
}

# 2 is a tick of a frame, 4 a lower one, 6 lasts 5 frames and is mostly on beats 2 and 4
my %drums = (2 => 42, 4 => 44, 6 => 38);
my %samples = (1 => 36, 2 => 45, 3 => 38, 5 => 76, 6 => 60, 7 => 61, 8 => 63, 9 => 64, 0xa => 48, 0xb => 45, 0xc => 64, 0xe => 43, 0xf => 41);

extract(songs => \%songs, lengths => 0xe874, periods => 0xe839, slides => 1, size => 7,
        sounds => sub { my ($sound, $length) = @_; return word(($length < 19 ? 0xe775 : 0xe765) + (($sound & 0x70) >> 3)); },
        drums => \%drums, samples => \%samples);
