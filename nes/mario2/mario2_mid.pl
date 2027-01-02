#!/usr/bin/perl
#
# mario2_mid.pl - mario2.nes (Super Mario Bros. 2) to midi generator
#

use strict;
use FindBin;
use lib "$FindBin::Bin/..";
use KondoSound;

load('mario2.nes', 0x8000 => 4, 0xa000 => 5);

# 01 to 80 are the songs the game puts in $0600, f1 to f6 bits 0 to 5 of $0603.  Bit 6 is the same as bit 0
my %titles = (1 => 'Overworld', 2 => 'Character Select', 4 => 'Underground', 8 => 'Boss', 0x10 => 'Starman', 0x20 => 'Subspace',
              0x40 => 'Wart', 0x80 => 'Title', 0xf1 => 'Mushroom and Warp', 0xf2 => 'Boss Clear', 0xf3 => 'Ending',
              0xf4 => 'Player Dies', 0xf5 => 'Game Over', 0xf6 => 'Crystal Ball');
my %songs;
foreach my $song (keys %titles) {
  my $bit = $song > 0xf0 ? $song - 0xf1 : int(log($song) / log(2) + 0.5);
  my $chain = $song == 0xf3 ? chain(0x9103, 0x910c, 0x9115, 8) : $song > 0xf0 ? [[$bit]] : chain(0x9103, 0x910c, 0x9115, $bit);
  # The title is a ragtime: in 2/4 its notes are sixteenths
  $songs{$song} = [$titles{$song}, 0x9000, 0x9000, $chain, $song == 0x80 && 2];
}

# 2 is a tick of a frame, 4 a lower one, 6 lasts 5 frames.  10 is beyond the table: a lower noise that fades in 4 frames.
# The samples are two bongos
my %drums = (2 => 42, 4 => 44, 6 => 46, 0x10 => 38);

extract(songs => \%songs, lengths => 0x8f00, periods => 0x8747, sounds => \&sounds, silence => 256,
        percussion => sub { return $_[0] == 4 || $_[0] == 0x10; },
        drums => \%drums, samples => {1 => 61, 0x10 => 60});

sub sounds {
  my ($sound, $length) = @_;
  my $tables = {0x90 => [0xa224, 0xa1e4], 0xa0 => [0xa27b, 0xa23b], 0xb0 => [0xa2d3, 0xa293], 0xc0 => [0xa2ea, 0xa301],
                0xd0 => [0xa381, 0xa341], 0xe0 => [0xa224, 0xa1e4], 0xf0 => [0xa398, 0xa3af]}->{$sound} || [0xa1cd, 0xa18d];
  return $tables->[$length >= 19];
}
