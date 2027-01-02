#!/usr/bin/perl
#
# dodge_mid.pl - dodge.nes (Super Dodge Ball) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use TechnosSound;

# 14 to 1b are in the table of the teams' courts (F36B, in the order of F289).  21, 24, 26 to 28 and 2d are the same as 20, 23, 1f, 29 and 2b
my %titles = (0x14 => 'Japan', 0x15 => 'England', 0x16 => 'Iceland', 0x17 => 'Kenya', 0x18 => 'China', 0x19 => 'All Stars', 0x1a => 'India',
              0x1b => 'USSR', 0x1c => 'Last Match', 0x20 => 'Match Start', 0x22 => 'Match Won', 0x23 => 'Match Lost', 0x29 => 'Menu', 0x2c => 'Ending');
my @songs = (0x14 .. 0x20, 0x22, 0x23, 0x25, 0x29 .. 0x2c);

# One noise is the snare drum and the toms.  The pitch on beats 2 and 4 is the snare drum, mostly 8
my %snares = (0x15 => 4, 0x16 => 5, 0x17 => 5, 0x18 => 5, 0x1a => 7, 0x1c => 9, 0x1f => 7, 0x20 => 5, 0x22 => 7, 0x2a => 9, 0x2b => 6);
my @toms = (49, 49, 50, 50, 50, 50, 50, 48, 48, 47, 45, 45, 43, 43, 41, 41);

extract(file => 'dodge.nes', bank => 0, songs => 0x8780, drums => \&drum,
        titles => {map { $_ => [$titles{$_} || sprintf('Song %02x', $_), $_ == 0x16 || $_ == 0x17 ? 16 : 12] } @songs});

sub drum {
  my ($note, $sound) = @_;
  return $note > 0xc ? 36 : 37 if $sound == 0x8969;  # very short and loud
  return $note > 7 ? 44 : 42 if $sound == 0x8976;    # very short and soft
  return 49 if $sound == 0x895c;                     # long
  return $note == ($snares{$TechnosSound::song} || 8) ? 38 : $toms[$note];
}
