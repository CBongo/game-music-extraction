#!/usr/bin/perl
#
# contra_mid.pl - contra.nes (Contra) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use KonamiSound;

open my $nes, '<', 'contra.nes' or die "couldn't open contra.nes: $!\n";
binmode $nes;
seek $nes, 0x4010, 0;
read $nes, my $data, 0x4000;

my %titles = (0x26 => ['Title', 36], 0x2a => ['Jungle', 24], 0x2e => ['Waterfall', 24], 0x32 => ['Snow Field', 24],
              0x36 => ['Energy Zone', 12], 0x3a => ['Alien Lair', 28], 0x3e => ['Base', 24], 0x42 => ['Base Boss', 28],
              0x46 => ['Stage Clear', 28], 0x4a => ['Ending', 24], 0x4e => ['Game Over', 28]);
# Sound 02, a tick of 2 frames, is the hi-hat.  The samples are a kick drum (20 ms at 120 Hz) and a snare drum
my %drums = (0 => [42], 1 => [undef, 36], 2 => [undef, 38], 3 => [42, 36], 4 => [42, 38], 5 => [49], 6 => [42, 36], 7 => [42, 38]);

extract(data => $data, format => 'contra', sounds => 0x88e8, envelopes => 0x8001, titles => \%titles, drums => \%drums);
