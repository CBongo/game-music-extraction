#!/usr/bin/perl
#
# rcransom_mid.pl - rcransom.nes (River City Ransom) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use TechnosSound;

# 02 to 06 are in the table of places (F057), 07 to 0b in that of the gangs' bosses (bank 9, B9AF).  0c is the same as 02
my %titles = (1 => 'Character Select', 2 => 'Streets', 4 => 'Place 04', 5 => 'Places 0b 15 16', 6 => 'River City High', 7 => 'Simon',
              8 => 'Ivan and Tex', 9 => 'Bosses', 0xa => 'Randy and Andy', 0xb => 'Cyndi');
my @songs = grep { $_ != 0xc } 1 .. 0x13;

# A very short low noise, a soft tick, the snare drum on beats 2 and 4, and the same noise at seven pitches from high to low
my @drums = (36, 42, 38, 50, 48, 47, 45, 43, 41, 41);

extract(file => 'rcransom.nes', bank => 5, songs => 0x8800, titles => {map { $_ => [$titles{$_} || sprintf('Song %02x', $_), 12] } @songs},
        drum_sounds => 1, drums => sub { return $drums[$_[0]]; });
