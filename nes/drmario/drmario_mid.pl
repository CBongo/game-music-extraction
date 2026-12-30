#!/usr/bin/perl
#
# drmario_mid.pl - drmario.nes (Dr. Mario) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use TanakaSound;

open my $nes, '<', 'drmario.nes' or die "couldn't open drmario.nes: $!\n";
binmode $nes;
seek $nes, 0x10, 0;
read $nes, my $data, 0x8000;

# The songs, by the places in the game code that start them (docs/nes-driver-check.md).  03 is silence, for playing without music,
# and 0d has the same data as 08
my %titles = (1 => 'Level 20 Clear', 2 => 'Chill', 4 => 'Fever', 5 => 'Game Over', 6 => 'Options', 7 => 'Title', 8 => 'Cutscene',
              9 => 'Fever Clear', 0xa => 'Chill Clear', 0xb => 'VS Game Over', 0xc => 'UFO');

extract(data => $data, index => 0xe261, headers => 0xe26e, durations => 0xe204, envelopes => 0xe018, titles => \%titles,
        noise => \&noise, sample => \&sample);

# Four pitches that all fade within 4 frames, and silence (1).  The snare drum is a sample, so they are hi-hats
sub noise {
  my ($c) = @_;
  return {0 => 42, 4 => 42, 7 => 44, 0xa => 46}->{$c & 0x1f};
}

# Two samples at two speeds each.  40 (180 Hz) is on beats 1 and 3 and 80 on 2 and 4.  20 and 60 are short and higher
sub sample {
  my ($c) = @_;
  return {0x40 => 36, 0x80 => 38, 0x20 => 61, 0x60 => 60}->{$c & 0xe0};
}
