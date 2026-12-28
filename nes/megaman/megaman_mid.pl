#!/usr/bin/perl
#
# megaman_mid.pl - megaman.nes to midi generator
# chris bongaarts 23 may 2023
#

use FindBin;
use lib "$FindBin::Bin/..";
use CapcomSound;

$fname = "megaman.nes";

# The songs.  0x11 to 0x32 are sound effects: 14 megaman shoot, 15 enemy shoot, 19 megaman jump, 1c title start,
# 1f selection change, 20 megaman drop in/subscreen close, 21 clear points clink, 22 subscreen appear
@songtitles = ('00', 'Stage Select', 'Selection Made', '03', '04', 'Cutman', 'Fireman (06)', 'Fireman', 'Bombman',
               'Elecman', 'Gutsman', '0b', 'Dr. Wily 1', '0d', 'Credits', 'Iceman', 'Dr. Wily 2');

open NES, "< $fname" or die "couldn't open $fname: $!\n";
binmode NES;

#sound stuff is in PRG bank 4
seek NES, 0x10 + 0x4000 * 4, 0;
read NES, $buf, 0x4000;
close NES;

extract(data => $buf, songs => 0x9a60, durations => 0x9981, titles => \@songtitles, kicks => {}, noise => \&noise_drum);

# Period 5 is the snare drum on beats 2 and 4 in most songs, and the steady beat in the songs that have no other
sub noise_drum {
  my ($period) = @_;
  my %hihat = map {$_ => 1} (0x03, 0x05, 0x0d, 0x10);
  return 42 if $period == 3 || $period == 6 || $period == 5 && $hihat{$CapcomSound::cursong};
  return 38;
}
