#!/usr/bin/perl
#
# zelda2_mid.pl - zelda2.nes (Zelda II: The Adventure of Link) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use KondoSound;

load('zelda2.nes', 0x8000 => 12, 0xa000 => 13);

# The high digit is the kind of place ($0707), the low one the song: bit 0 of $EB is song 1.  Songs 1 are intros that go on to
# songs 2, and are written with them.  Places 1 and 2 have the same songs, and also 3 and 4.  f1 is the title, a chain of five
my %titles = (0x02 => 'Overworld', 0x03 => 'Battle', 0x05 => 'Overworld Item', 0x12 => 'Town', 0x13 => 'House', 0x15 => 'Town Item',
              0x32 => 'Palace', 0x34 => 'Boss', 0x35 => 'Palace Item', 0x37 => 'Crystal Placed', 0x52 => 'Great Palace',
              0x53 => 'Triforce', 0x54 => 'Ending', 0x55 => 'Great Palace Item', 0x56 => 'Zelda Awakes', 0x57 => 'Last Boss',
              0xf1 => 'Title');
my %places = (0 => 0xa000, 1 => 0xa3ca, 3 => 0xa62f, 5 => 0xa936, 0xf => 0x84da);
my %repeats = map { $_ => 1 } 0x02, 0x03, 0x12, 0x13, 0x32, 0x34, 0x52, 0x53, 0x54, 0x57;
my %songs;
foreach my $song (keys %titles) {
  my ($place, $n) = ($places{$song >> 4}, $song & 0xf);
  my @parts = map { [list($place, $_)] } $song == 0xf1 ? (1 .. 5) : $n == 2 ? (1, 2) : ($n);
  my $intro = @parts > 1 ? @{$parts[0]} : 0;
  $songs{$song} = [$titles{$song}, undef, undef, [[map { @$_ } @parts], $repeats{$song} || $song == 0xf1 ? $intro : undef]];
}

# The game has one short noise, in the rhythms of a snare drum.  The title has others
extract(songs => \%songs, lengths => 0, quarter => 3, header => \&header, packed => \&packed, key => \&key, level => \&level,
        echo => {0x84da + 0x1f => 8}, drums => {0 => 0, 2 => 42, 8 => 38, 0xa => 38});

sub packed { return $_[0] >= 0x9000; }

# Addresses of the headers of a song's segments
sub list {
  my ($place, $n) = @_;
  my @segments;
  for (my $p = $place + byte($place + $n - 1); byte($p); $p++) {
    push @segments, $place + byte($p);
  }
  return @segments;
}

sub header {
  my ($segment) = @_;
  my ($table, $data) = (byte($segment), word($segment + 1));
  my ($triangle, $square, $noise) = map { $_ ? $data + $_ : undef } map { byte($segment + $_) } 3 .. 5;
  return ((packed($segment) ? 0x914d : 0x8084) + $table, $square, $data, $triangle, $noise);
}

# The title is played two semitones higher than it is written
sub key {
  my ($v, $c) = @_;
  return undef if $c == 2;
  my $at = $KondoSound::song == 0xf1 ? 0x808f + $c + 4 : 0x918f + $c;
  return period_key(byte($at) << 8 | byte($at + 1));
}

sub level {
  my ($v, $segment, $frames, $n) = @_;
  # Songs 3 are softer
  return byte(0x9135 + (($KondoSound::song & 0xf) == 3 ? 0x18 : 0x2f) / 2) & 0xf if packed($segment);
  # The notes of the first part of the title get louder
  my $start = $segment == 0x84da + 0x1f && 0x22 + 2 * $n < 0x5f ? 0x22 + 2 * $n : 0x5f;
  return loudest($frames, sub { return 0x8017 + byte($segment + ($v ? 6 : 7)) + ($start - $_[0] >> 2); });
}
