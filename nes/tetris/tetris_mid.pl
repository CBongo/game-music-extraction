#!/usr/bin/perl
#
# tetris_mid.pl - tetris.nes (Nintendo) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use TanakaSound;

open my $nes, '<', 'tetris.nes' or die "couldn't open tetris.nes: $!\n";
binmode $nes;
seek $nes, 0x10, 0;
read $nes, my $data, 0x8000;

# The songs, by the places in the game code that start them (docs/nes-driver-check.md).  The game never plays 01
my %titles = (1 => 'Title (unused)', 2 => 'Stage Clear', 3 => 'Music 1', 4 => 'Music 2', 5 => 'Music 3', 6 => 'Music 1 Fast',
              7 => 'Music 2 Fast', 8 => 'Music 3 Fast', 9 => 'High Score', 0xa => 'Ending');

extract(data => $data, index => 0xec23, headers => 0xec2d, durations => 0xebaf, envelopes => 0xea4a, titles => \%titles,
        noise => \&noise);

# Three pitches that all fade within 4 frames, and silence (1)
sub noise {
  my ($c) = @_;
  return {4 => 42, 7 => 38, 0xa => 38}->{$c & 0x3f};
}
