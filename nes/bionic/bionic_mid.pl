#!/usr/bin/perl
#
# bionic_mid.pl - bionic.nes to midi generator
# chris bongaarts 24 april 2025
#

use FindBin;
use lib "$FindBin::Bin/..";
use CapcomSound;

$fname = "bionic.nes";

# The songs.  0x10 to 0x3f are sound effects: 10 gun shoot, 11 rocket/wide/3way shoot, 12 arm grip, 13 arm throw,
# 14 arm fail, 15 injured, 16 dead, 17 door, 18 bullet hits wall, 19 arm fail, 1a enemy soldier dies, 3f pause
@songtitles = ('Game start A', 'Game start B', 'Area 5,6,10', 'Area 1,3,4,7', 'Area 12', 'Area 2,9,11', 'Area 8', 'Boss',
               'Albatross', 'Meet with enemy', 'Neutral zone', 'Area select', 'Area clear', 'Game win', 'Game over', 'Credits');
@songtitles[0x40 .. 0x44] = ('Boss Dialogue', 'Intro Part 1', 'Intro Part 2', 'Intro Part 3', 'Ending');

open NES, "< $fname" or die "couldn't open $fname: $!\n";
binmode NES;

#sound stuff is in PRG bank C
seek NES, 0x10 + 0x4000 * 0xC, 0;
read NES, $buf, 0x4000;
close NES;

extract(data => $buf, songs => 0x8a50, durations => 0x8975, titles => \@songtitles, kicks => {}, noise => \&noise_drum);

# All noises but one fade within 6 frames.  Most songs have only one, in the rhythm of a marching snare drum.
# The mixed songs have a high one (3) and a lower one (5), and others in fills, mostly falling
sub noise_drum {
  my ($period) = @_;
  my %mixed = map {$_ => 1} (0x07, 0x0c, 0x0e, 0x0f, 0x41, 0x43);
  my %tom = (1 => 50, 2 => 48, 4 => 47, 6 => 45, 7 => 43);
  return $period == 2 ? 46 : 42 if $CapcomSound::cursong == 0x02;  # steady, with accents
  return 49 if $CapcomSound::cursong == 0x42;  # a single slow swell
  return 38 if !$mixed{$CapcomSound::cursong} || $period == 5;
  return $period == 3 ? 42 : $tom{$period} || 41;
}
