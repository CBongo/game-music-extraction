#!/usr/bin/perl
#
# lwings_mid.pl - lwings.nes (Legendary Wings) to midi generator
#

use FindBin;
use lib "$FindBin::Bin/..";
use CapcomSound;

$fname = "lwings.nes";

# The songs, named after the places in the game code that start them (docs/nes-driver-check.md).  0x0f to 0x23 are sound effects
@songtitles = ('High Score', 'Game Over', 'Area Clear', 'Boss', 'Ending', 'Area 1', 'Area 2', 'Area 3', 'Area 4', 'Area 5',
               'Palace', 'Lucky', 'Danger', '0d', 'Palace Boss');

open NES, "< $fname" or die "couldn't open $fname: $!\n";
binmode NES;

#sound stuff is in PRG bank 5
seek NES, 0x10 + 0x4000 * 5, 0;
read NES, $buf, 0x4000;
close NES;

extract(data => $buf, songs => 0x9a50, durations => 0x9975, titles => \@songtitles, noise => \&noise_drum);

# Mostly a high noise in a steady rhythm and a lower one on some beats.  In the Palace the higher one is on beats 1 and 3
sub noise_drum {
  my ($period) = @_;
  return $period == 1 ? 46 : 38 if $CapcomSound::cursong == 0x0a;
  return $period >= 7 ? 38 : 42;
}
