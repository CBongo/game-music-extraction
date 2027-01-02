#!/usr/bin/perl
#
# punchout_mid.pl - punchout.nes (Mike Tyson's Punch-Out!!) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use KondoSound;

load('punchout.nes', 0x8000 => 8, 0xe000 => 15);

# The number of a song is that in $F6.  The missing ones are empty, except 0d, which is the same as 03.  The fighters' scripts start
# 05 to 07 and 10 to 1f (command EC).  10 is also for Great Tiger and Super Macho Man.  Only the numbers of the others are known
my %titles = (1 => 'Main Theme', 2 => 'Main Theme End', 3 => 'Main Theme Short', 5 => 'Title Bout Won', 6 => 'Bout Won',
              7 => 'Bout Lost', 0xc => 'Main Theme Medium', 0x10 => 'Von Kaiser', 0x11 => 'Glass Joe', 0x12 => 'Don Flamenco',
              0x13 => 'King Hippo', 0x14 => 'Soda Popinski', 0x15 => 'Piston Honda', 0x1d => 'Opponent Down', 0x1e => 'Mac Down',
              0x1f => 'Fight', map { $_ => sprintf 'Song %02x', $_ } 4, 8, 9, 0xa, 0xe, 0x1a);
my %songs;
foreach my $song (keys %titles) {
  my @segments;
  for (my $p = 0x9000 + byte(0x8fff + $song); byte($p); $p++) {
    push @segments, ($song < 0x10 ? 0x9069 : 0x90de) + byte($p);
  }
  $songs{$song} = [$titles{$song}, undef, undef, [\@segments, $song >= 0x1a ? 0 : undef]];
}

# 2 to 12 are noises of 50 to 150 ms, from high to low except 12, 1a to 22 ticks that fade, 26 and 2a cymbals of 39 frames
my %drums = (2 => 38, 6 => 42, 0xa => 42, 0xe => 44, 0x12 => 40, 0x16 => 0, 0x1a => 42, 0x1e => 44, 0x22 => 46, 0x26 => 49, 0x2a => 57);

extract(songs => \%songs, lengths => 0xf5bc, quarter => 3, header => \&header, key => \&key, level => \&level, drums => \%drums);

sub header {
  my ($segment) = @_;
  my $data = word($segment + 1);
  my ($triangle, $square, $noise) = map { $_ ? $data + $_ : undef } map { byte($segment + $_) } 3 .. 5;
  return (byte($segment), $square, $data, $triangle, $noise);
}

sub key {
  my ($v, $c) = @_;
  return $c == 2 ? undef : period_key(byte(0xf53c + $c) << 8 | byte(0xf53d + $c));
}

sub level {
  my ($v, $segment, $frames) = @_;
  my $sound = byte($segment + ($v ? 6 : 7));
  my $start = $sound >= 0x80 ? 0x7f : 0x3f;
  return loudest($frames, sub { return 0xf674 + $sound + ($start - $_[0] >> 2); });
}
