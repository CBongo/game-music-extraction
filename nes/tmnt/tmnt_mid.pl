#!/usr/bin/perl
#
# tmnt_mid.pl - tmnt.nes (Teenage Mutant Ninja Turtles) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use KonamiSound;

open my $nes, '<', 'tmnt.nes' or die "couldn't open tmnt.nes: $!\n";
binmode $nes;
seek $nes, 0x10, 0;
read $nes, my $data, 0x4000;

my %titles = (0x4e => ['Title', 28], 0x53 => ['Overhead 1', 28], 0x57 => ['Overhead 2', 40],
              0x5b => ['Areas 1 and 4', 32], 0x5f => ['Area 2', 16], 0x63 => ['Bomb Timer', 24],
              0x67 => ['Bomb Timer Fast', 20], 0x6b => ['Areas 3 and 6', 28], 0x6f => ['Area 5', 24],
              0x73 => ['Boss 1', 24], 0x77 => ['Fanfare', 24], 0x7b => ['Boss 2', 24], 0x7f => ['Area Clear', 28],
              0x83 => ['Boss Clear', 20], 0x87 => ['Ending', 24], 0x8b => ['Game Over', 28]);
# Noises, from short to long: 1 hi-hat, 3, 4 snare drum, 2 open hi-hat.  The sample is a kick drum (70 Hz).  0 and 5 to a aren't used
my %drums = (1 => [42], 2 => [46], 3 => [40], 4 => [38], 0xb => [undef, 36]);

extract(data => $data, format => 'tmnt', sounds => 0x918b, envelopes => 0xbeb0, titles => \%titles, drums => \%drums);
