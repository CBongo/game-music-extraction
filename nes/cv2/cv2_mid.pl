#!/usr/bin/perl
#
# cv2_mid.pl - cv2.nes (Castlevania II: Simon's Quest) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use KonamiSound;

open my $nes, '<', 'cv2.nes' or die "couldn't open cv2.nes: $!\n";
binmode $nes;
seek $nes, 0x10, 0;
read $nes, my $data, 0x4000;

my %titles = (0x39 => ['The Silence of Daylight', 32], 0x3d => ['Bloody Tears', 28], 0x41 => ['Dwelling of Doom', 32],
              0x45 => ['Monster Dance', 14], 0x49 => ['Within These Castle Walls', 24], 0x4d => ['Last Boss', 32],
              0x51 => ['Game Over', 28], 0x55 => ['Password', 20], 0x59 => ['Ending', 32]);
# The samples are a snare drum, which comes with the noise of 4 to 8, and a kick drum (56 Hz).  9 isn't used
my %drums = ((map { $_ => [42] } 0 .. 3), (map { $_ => [38] } 4 .. 8), 0xa => [undef, 38], 0xb => [undef, 36]);

extract(data => $data, format => 'cv2', sounds => 0x8137, envelopes => 0x8b3a, titles => \%titles, drums => \%drums);
