#!/usr/bin/perl
#
# lifeforce_mid.pl - lifeforce.nes (Life Force) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use KonamiSound;

open my $nes, '<', 'lifeforce.nes' or die "couldn't open lifeforce.nes: $!\n";
binmode $nes;
seek $nes, 0xc010, 0;
read $nes, my $data, 0x4000;

my %titles = (0x22 => ['Unknown 1', 24], 0x25 => ['Stage 1', 16], 0x28 => ['Stage 2', 24], 0x2b => ['Stage 3', 24],
              0x2e => ['Stage 4', 16], 0x31 => ['Stage 5', 28], 0x34 => ['Unknown 2', 28], 0x37 => ['Stage 6', 16],
              0x3a => ['Boss', 16], 0x3d => ['Game Over', 20], 0x40 => ['Ending', 20], 0x43 => ['Start', 24]);
# Two noises.  The one of 9 is lower and longer, and falls on the first beat
my %drums = (9 => [36], 0xa => [38]);

extract(data => $data, format => 'lifeforce', sounds => 0xa680, envelopes => 0, titles => \%titles, drums => \%drums);
